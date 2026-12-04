// Command main-account-provision creates missing Main-bound New API users.
// Input is a verified Main profile from a private, trusted operator path only.
package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/mail"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"

	"github.com/QuantumNous/new-api/common"
	"github.com/QuantumNous/new-api/model"
	"github.com/QuantumNous/new-api/oauth"
	"github.com/glebarez/sqlite"
	"gorm.io/driver/mysql"
	"gorm.io/driver/postgres"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
	gormlogger "gorm.io/gorm/logger"
)

const providerID = 1
const inputLimit = 1024

type profile struct {
	Subject  string `json:"subject"`
	Username string `json:"username"`
	Email    string `json:"email"`
}

type result struct {
	Status string `json:"status"`
}

var subjectPattern = regexp.MustCompile(`^[1-9][0-9]{0,31}$`)
var errInput = errors.New("invalid_verified_profile")
var errDB = errors.New("provision_database_unavailable")
var errProvider = errors.New("main_provider_not_ready")

func textField(text string, limit int) bool {
	return text != "" && strings.TrimSpace(text) == text && utf8.ValidString(text) &&
		utf8.RuneCountInString(text) <= limit && strings.IndexFunc(text, unicode.IsControl) == -1
}

func readProfile(r io.Reader) (profile, error) {
	var p profile
	b, err := io.ReadAll(io.LimitReader(r, inputLimit+1))
	if err != nil || len(b) > inputLimit || !utf8.Valid(b) {
		return p, errInput
	}
	// Require an object with each exact field exactly once, without a second JSON value.
	d := json.NewDecoder(strings.NewReader(string(b)))
	t, err := d.Token()
	if err != nil || t != json.Delim('{') {
		return p, errInput
	}
	seen := make(map[string]bool, 3)
	for d.More() {
		token, err := d.Token()
		key, ok := token.(string)
		if err != nil || !ok || seen[key] {
			return p, errInput
		}
		seen[key] = true
		var value *string
		if d.Decode(&value) != nil || (value == nil && key != "email") {
			return p, errInput
		}
		switch key {
		case "subject":
			p.Subject = *value
		case "username":
			p.Username = *value
		case "email":
			if value != nil {
				if !textField(*value, 50) {
					return p, errInput
				}
				p.Email = strings.ToLower(*value)
			}
		default:
			return p, errInput
		}
	}
	if t, err := d.Token(); err != nil || t != json.Delim('}') {
		return p, errInput
	}
	var extra json.RawMessage
	if d.Decode(&extra) != io.EOF || !subjectPattern.MatchString(p.Subject) ||
		!textField(p.Username, model.UserNameMaxLength) || !seen["email"] {
		return p, errInput
	}
	if p.Email != "" {
		addr, err := mail.ParseAddress(p.Email)
		if err != nil || addr.Address != p.Email {
			return p, errInput
		}
	}
	return p, nil
}

func openDB(apply bool, getEnv func(string) string) (*gorm.DB, error) {
	dsn, path := getEnv("SQL_DSN"), getEnv("SQLITE_PATH")
	var driver gorm.Dialector
	switch {
	case (dsn == "" || dsn == "local") && path != "":
		if !filepath.IsAbs(path) {
			return nil, errDB
		}
		info, err := os.Lstat(path)
		if err != nil || !info.Mode().IsRegular() {
			return nil, errDB
		}
		mode := "ro"
		if apply {
			mode = "rw"
		}
		u := url.URL{Path: filepath.ToSlash(path)}
		driver = sqlite.Open("file:" + u.EscapedPath() + "?mode=" + mode)
	case strings.HasPrefix(dsn, "postgres://") || strings.HasPrefix(dsn, "postgresql://"):
		driver = postgres.New(postgres.Config{DSN: dsn, PreferSimpleProtocol: true})
	case dsn != "" && dsn != "local" && !strings.HasPrefix(dsn, "local"):
		if !strings.Contains(dsn, "parseTime=") {
			join := "?"
			if strings.Contains(dsn, "?") {
				join = "&"
			}
			dsn += join + "parseTime=true"
		}
		driver = mysql.Open(dsn)
	default:
		return nil, errDB
	}
	db, err := gorm.Open(driver, &gorm.Config{Logger: gormlogger.Default.LogMode(gormlogger.Silent)})
	if err != nil {
		return nil, errDB
	}
	return db, nil
}

func lockForApply(db *gorm.DB, apply bool) *gorm.DB {
	if apply {
		return db.Clauses(clause.Locking{Strength: "UPDATE"})
	}
	return db
}

func provision(db *gorm.DB, p profile, apply bool) (result, error) {
	r := result{}
	// Use the native provider row lock, shared with the original JIT writer.
	// SQLite write serialization + existing unique constraints fail closed on races.
	err := db.Transaction(func(tx *gorm.DB) error {
		var provider model.CustomOAuthProvider
		if err := lockForApply(tx, apply).Select("id", "slug", "enabled", "client_id",
			"user_id_field", "username_field", "display_name_field", "email_field", "user_info_endpoint",
			"token_endpoint", "authorization_endpoint", "auth_style", "access_policy").First(&provider, providerID).Error; err != nil {
			return errDB
		}
		if strings.TrimSpace(provider.AccessPolicy) != "" ||
			oauth.NewGenericOAuthProvider(&provider).ValidateMainProfileConfiguration() != nil {
			return errProvider
		}
		var bindings []model.UserOAuthBinding
		if err := lockForApply(tx, apply).Select("user_id", "provider_user_id").
			Where("provider_id = ? AND provider_user_id = ?", providerID, p.Subject).Limit(2).Find(&bindings).Error; err != nil {
			return errDB
		}
		if len(bindings) > 1 || (len(bindings) == 1 && bindings[0].ProviderUserId != p.Subject) {
			r.Status = "conflict"
			return nil
		}
		if len(bindings) == 1 {
			var existing model.User
			err := lockForApply(tx, apply).Select("id", "status").First(&existing, bindings[0].UserId).Error
			if errors.Is(err, gorm.ErrRecordNotFound) || (err == nil && existing.Status != common.UserStatusEnabled) {
				r.Status = "conflict"
				return nil
			}
			if err != nil {
				return errDB
			}
			// Existing mappings are authoritative; do not synchronize their profile or role.
			r.Status = "present"
			return nil
		}
		var count int64
		conflicts := tx.Unscoped().Model(&model.User{})
		if p.Email == "" {
			conflicts = conflicts.Where("LOWER(username) = ?", strings.ToLower(p.Username))
		} else {
			conflicts = conflicts.Where(
				"LOWER(username) = ? OR LOWER(email) = ?", strings.ToLower(p.Username), p.Email,
			)
		}
		if err := conflicts.Count(&count).Error; err != nil {
			return errDB
		}
		if count > 0 {
			r.Status = "conflict"
			return nil
		}
		if !apply {
			r.Status = "missing"
			return nil
		}
		// No login, token, password, quotas, role sync, or invitation rewards.
		// Explicitly create a common user; native model defaults supply the group.
		// Use the native insertion helper but never commit non-zero signup credits.
		user := model.User{Username: p.Username, DisplayName: p.Username, Email: p.Email,
			Role: common.RoleCommonUser, Status: common.UserStatusEnabled}
		if err := user.InsertWithTx(tx, 0); err != nil {
			return errDB
		}
		if user.Quota != 0 {
			return errDB
		}
		binding := model.UserOAuthBinding{UserId: user.Id, ProviderId: providerID, ProviderUserId: p.Subject}
		if err := model.CreateUserOAuthBindingWithTx(tx, &binding); err != nil {
			return errDB
		}
		r.Status = "created"
		return nil
	}, &sql.TxOptions{ReadOnly: !apply})
	// A driver/commit error can contain a DSN or row. Never return it.
	if err != nil {
		if errors.Is(err, errProvider) {
			return result{}, errProvider
		}
		return result{}, errDB
	}
	return r, nil
}

func run(args []string, in io.Reader, out io.Writer, getEnv func(string) string) error {
	apply := len(args) == 1 && args[0] == "--apply"
	if len(args) != 0 && !apply {
		return errInput
	}
	p, err := readProfile(in)
	if err != nil {
		return err
	}
	if getEnv("MAIN_OAUTH_ACCOUNT_SYNC_ENABLED") != "true" || !oauth.MainAccountSyncEnabled() {
		return errProvider
	}
	db, err := openDB(apply, getEnv)
	if err != nil {
		return err
	}
	conn, err := db.DB()
	if err != nil {
		return errDB
	}
	defer conn.Close()
	conn.SetMaxOpenConns(1)
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	// A standalone CLI never loads native startup options. Explicitly guarantee
	// zero signup credit before invoking the native helper.
	common.QuotaForNewUser = 0
	r, err := provision(db.WithContext(ctx), p, apply)
	if err != nil {
		return err
	}
	if err := json.NewEncoder(out).Encode(r); err != nil {
		return errors.New("provision_output_unavailable")
	}
	return nil
}

func main() {
	if err := run(os.Args[1:], os.Stdin, os.Stdout, os.Getenv); err != nil {
		fmt.Fprintln(os.Stderr, err.Error())
		os.Exit(1)
	}
}
