package main

import (
	"fmt"
	"path/filepath"
	"strings"
	"testing"

	"github.com/QuantumNous/new-api/common"
	"github.com/QuantumNous/new-api/model"
	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
	gormlogger "gorm.io/gorm/logger"
)

func fixture(t *testing.T) *gorm.DB {
	t.Helper()
	t.Setenv("CUSTOM_OAUTH_PKCE_PROVIDERS", "pingxingxian")
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{Logger: gormlogger.Default.LogMode(gormlogger.Silent)})
	if err != nil {
		t.Fatal(err)
	}
	conn, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { conn.Close() })
	conn.SetMaxOpenConns(1)
	if err := db.AutoMigrate(&model.User{}, &model.UserOAuthBinding{}, &model.CustomOAuthProvider{}, &model.Option{}, &model.Redemption{}); err != nil {
		t.Fatal(err)
	}
	provider := model.CustomOAuthProvider{
		Id: providerID, Name: "Synthetic Main", Slug: "pingxingxian", Enabled: true,
		ClientId: "parallellines-newapi", AuthStyle: 2,
		UserIdField: "sub", UsernameField: "preferred_username", DisplayNameField: "name", EmailField: "email",
		AuthorizationEndpoint: "https://pingxingxian.space/auth/oidc/auth",
		TokenEndpoint:         "https://pingxingxian.space/auth/oidc/token",
		UserInfoEndpoint:      "https://pingxingxian.space/auth/oidc/me",
	}
	if err := db.Create(&provider).Error; err != nil {
		t.Fatal(err)
	}
	return db
}

func countUsers(t *testing.T, db *gorm.DB, want int64) {
	t.Helper()
	var got int64
	if err := db.Unscoped().Model(&model.User{}).Count(&got).Error; err != nil || got != want {
		t.Fatalf("user count %d, want %d; error %v", got, want, err)
	}
}

func expect(t *testing.T, db *gorm.DB, p profile, apply bool, status string) {
	t.Helper()
	if got, err := provision(db, p, apply, false); err != nil || got.Status != status {
		t.Fatalf("provision(%v) returned %q, %v; want %q", apply, got.Status, err, status)
	}
}

func TestInputValidation(t *testing.T) {
	got, err := readProfile(strings.NewReader(`{"subject":"9007199254740993","username":"Example","email":"USER@sample.invalid"}`))
	if err != nil || got.Subject != "9007199254740993" || got.Email != "user@sample.invalid" {
		t.Fatalf("parse valid input: %v", err)
	}
	for _, bad := range []string{
		`{"subject":13,"username":"A","email":"a@sample.invalid"}`,
		`{"subject":"013","username":"A","email":"a@sample.invalid"}`,
		`{"subject":"13","subject":"14","username":"A","email":"a@sample.invalid"}`,
		`{"subject":"13","username":"A","email":"a@sample.invalid","role":"admin"}`,
		`{"subject":"13","username":"A","email":"a@sample.invalid"}{}`,
		`{"subject":"13","username":"A","email":"A Person <a@sample.invalid>"}`,
	} {
		if _, err := readProfile(strings.NewReader(bad)); err != errInput {
			t.Fatalf("accepted invalid input")
		}
	}
}

func TestPhoneProjectionsMayShareNoEmailButNotSubjectOrUsername(t *testing.T) {
	db := fixture(t)
	one, err := readProfile(strings.NewReader(`{"subject":"31","username":"PhoneOne","email":null}`))
	if err != nil || one.Email != "" {
		t.Fatalf("valid phone profile rejected: %v", err)
	}
	expect(t, db, one, true, "created")
	expect(t, db, one, true, "present")
	expect(t, db, profile{Subject: "32", Username: "PhoneTwo"}, true, "created")
	expect(t, db, profile{Subject: "33", Username: "PhoneOne"}, true, "conflict")
	countUsers(t, db, 2)
	for _, bad := range []string{
		`{"subject":"31","username":"PhoneOne"}`,
		`{"subject":"31","username":"PhoneOne","email":""}`,
	} {
		if _, err := readProfile(strings.NewReader(bad)); err != errInput {
			t.Fatal("missing or malformed email accepted")
		}
	}
}

func TestPreviewCreateAndExistingImmutable(t *testing.T) {
	db := fixture(t)
	p := profile{Subject: "17", Username: "Example", Email: "example@sample.invalid"}
	expect(t, db, p, false, "missing")
	countUsers(t, db, 0)
	expect(t, db, p, true, "created")
	var u model.User
	if err := db.First(&u).Error; err != nil || u.Username != p.Username || u.Email != p.Email ||
		u.Quota != 0 || u.Role != common.RoleCommonUser || u.AccessToken != nil || u.Password != "" {
		t.Fatalf("unexpected new user: %v", err)
	}
	if err := db.Model(&u).Updates(map[string]any{"quota": 1247, "role": common.RoleAdminUser}).Error; err != nil {
		t.Fatal(err)
	}
	renamed := p
	renamed.Username = "Renamed"
	renamed.Email = "renamed@sample.invalid"
	expect(t, db, renamed, false, "present")
	expect(t, db, renamed, true, "present")
	countUsers(t, db, 1)
	if err := db.First(&u, u.Id).Error; err != nil || u.Username != p.Username || u.Email != p.Email ||
		u.Quota != 1247 || u.Role != common.RoleAdminUser {
		t.Fatalf("existing user changed: %v", err)
	}
}

func TestCollisionIncludesSoftDeletedAndDisabledBinding(t *testing.T) {
	db := fixture(t)
	p := profile{Subject: "19", Username: "Former", Email: "former@sample.invalid"}
	expect(t, db, p, true, "created")
	var u model.User
	if err := db.First(&u).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Model(&u).Update("status", common.UserStatusDisabled).Error; err != nil {
		t.Fatal(err)
	}
	expect(t, db, p, true, "conflict")
	if err := db.Delete(&u).Error; err != nil {
		t.Fatal(err)
	}
	expect(t, db, p, false, "conflict")
	expect(t, db, profile{"20", "former", "other@sample.invalid", ""}, true, "conflict")
	expect(t, db, profile{"21", "Other", "former@sample.invalid", ""}, true, "conflict")
	countUsers(t, db, 1)
}

func TestUnknownPolicyAndNonzeroGiftFailClosed(t *testing.T) {
	db := fixture(t)
	p := profile{"19", "Example", "example@sample.invalid", ""}
	original := common.QuotaForNewUser
	common.QuotaForNewUser = 7
	t.Cleanup(func() { common.QuotaForNewUser = original })
	if _, err := provision(db, p, true, false); err != errDB {
		t.Fatalf("nonzero credit path must roll back: %v", err)
	}
	countUsers(t, db, 0)
	if err := db.Model(&model.CustomOAuthProvider{}).Where("id = ?", providerID).Update("access_policy", "{}").Error; err != nil {
		t.Fatal(err)
	}
	if _, err := provision(db, p, true, false); err != errProvider {
		t.Fatalf("unsupported access policy accepted: %v", err)
	}
	countUsers(t, db, 0)
}

func TestOpenDBRequiresExistingFileAndUsesReadOnlyMode(t *testing.T) {
	path := filepath.Join(t.TempDir(), "new-api.db")
	get := func(name string) string {
		if name == "SQLITE_PATH" {
			return path
		}
		return ""
	}
	if _, err := openDB(true, get); err != errDB {
		t.Fatal("opening write mode must not create a missing database")
	}
	raw, err := gorm.Open(sqlite.Open(path), &gorm.Config{Logger: gormlogger.Default.LogMode(gormlogger.Silent)})
	if err != nil {
		t.Fatal(err)
	}
	if err := raw.Exec("CREATE TABLE dry_test (id INTEGER PRIMARY KEY)").Error; err != nil {
		t.Fatal(err)
	}
	conn, _ := raw.DB()
	conn.Close()
	db, err := openDB(false, get)
	if err != nil {
		t.Fatal("opening existing database in read-only mode failed")
	}
	ro, _ := db.DB()
	t.Cleanup(func() { ro.Close() })
	if err := db.Exec("INSERT INTO dry_test(id) VALUES (1)").Error; err == nil {
		t.Fatal("dry-run SQLite connection accepted a write")
	}
	db, err = openDB(true, get)
	if err != nil {
		t.Fatal("opening existing database in write mode failed")
	}
	rw, _ := db.DB()
	t.Cleanup(func() { rw.Close() })
	if err := db.Exec("INSERT INTO dry_test(id) VALUES (1)").Error; err != nil {
		t.Fatal("write-mode SQLite connection rejected synthetic insert")
	}
}

func TestVerifiedSignupGiftDoesNotRepeatAfterSpending(t *testing.T) {
	db := fixture(t)
	p := profile{"25", "Signup", "example@sample.invalid", ""}
	if err := db.Create(&model.Option{Key: "QuotaPerUnit", Value: "430000"}).Error; err != nil {
		t.Fatal(err)
	}
	expect(t, db, p, true, "created") // 先由登录或普通补号建钱包
	r, err := provision(db, p, true, true)
	if err != nil || r.Status != "created" {
		t.Fatal(r, err)
	}
	var user model.User
	if db.First(&user).Error != nil || user.Quota != 430000 {
		t.Fatal("wrong initial credit")
	}
	db.Model(&user).Update("quota", 71)
	r, err = provision(db, p, true, true)
	if err != nil || r.Status != "present" {
		t.Fatal(r, err)
	}
	if db.First(&user).Error != nil || user.Quota != 71 {
		t.Fatal("signup replay changed spent balance")
	}
}

func TestMainProfileBoundsAndDisplayName(t *testing.T) {
	db := fixture(t)
	name, display := strings.Repeat("名", 32), strings.Repeat("显", 80)
	email := strings.Repeat("u", 64) + "@" + strings.Repeat("a", 63) + "." + strings.Repeat("b", 63) + "." + strings.Repeat("c", 61)
	data := fmt.Sprintf(`{"subject":"31","username":"%s","email":"%s","display_name":"%s"}`, name, email, display)
	p, err := readProfile(strings.NewReader(data))
	if err != nil || len(email) != 254 {
		t.Fatal(err, len(email))
	}
	expect(t, db, p, true, "created")
	var u model.User
	if db.First(&u).Error != nil || u.Username != name || u.Email != email || u.DisplayName != display {
		t.Fatal("profile truncated")
	}
}

func TestSignupCreatesGrantAtomicallyAndNotDuringPreview(t *testing.T) {
	db := fixture(t)
	p := profile{Subject: "71", Username: "Wallet", Email: "wallet@example.invalid"}
	if _, err := provision(db, p, false, true); err != nil {
		t.Fatal(err)
	}
	countUsers(t, db, 0)
	if err := db.Create(&model.Option{Key: "QuotaForNewUser", Value: "10"}).Error; err != nil {
		t.Fatal(err)
	}
	if _, err := provision(db, p, true, true); err != errProvider {
		t.Fatal("global and campaign gifts must not overlap", err)
	}
	countUsers(t, db, 0)
	if err := db.Model(&model.Option{}).Where(map[string]interface{}{"key": "QuotaForNewUser"}).Update("value", "0").Error; err != nil {
		t.Fatal(err)
	}
	res, err := provision(db, p, true, true)
	if err != nil || res.Status != "created" {
		t.Fatal(res, err)
	}
	var user model.User
	if db.First(&user).Error != nil || user.Quota != int(common.QuotaPerUnit) {
		t.Fatal("fresh wallet missing grant")
	}
	var receipt model.Redemption
	if db.First(&receipt).Error != nil || receipt.UsedUserId != user.Id {
		t.Fatal("missing audit record")
	}
	if err := db.Delete(&receipt).Error; err != nil {
		t.Fatal(err)
	}
	res, err = provision(db, p, true, true)
	if err != nil || res.Status != "present" {
		t.Fatal(res, err)
	}
	if db.First(&user).Error != nil || user.Quota != int(common.QuotaPerUnit) {
		t.Fatal("archiving coupon repeated gift")
	}
}
