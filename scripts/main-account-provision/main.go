// Command main-account-provision creates missing Main-bound New API users.
// Input is a verified Main profile from a private, trusted operator path only.
package main

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math/big"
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
	"github.com/go-redis/redis/v8"
	"gorm.io/driver/mysql"
	"gorm.io/driver/postgres"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
	gormlogger "gorm.io/gorm/logger"
)

const providerID = 1

// 私有 JSON 支持 32/80/254 字符的完整资料，包括 Unicode 转义。
const inputLimit = 8192

type profile struct {
	Subject     string `json:"subject"`
	Username    string `json:"username"`
	Email       string `json:"email"`
	DisplayName string `json:"display_name,omitempty"`
}

type result struct {
	Status string `json:"status"`
	userID int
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
		case "display_name":
			if !textField(*value, 80) {
				return p, errInput
			}
			p.DisplayName = *value
		case "email":
			if value != nil {
				if !textField(*value, 254) {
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
		!textField(p.Username, 32) || !seen["email"] {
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

// signupCredit 在同一钱包事务内登记已使用的注册赠券并加余额；普通补号绝不调用。
func signupCredit(tx *gorm.DB, p profile, id int, apply bool, r *result) error {
	digest := sha256.Sum256([]byte("pingx:verified-signup:usd1:v1:" + p.Subject))
	key := fmt.Sprintf("%x", digest[:16])
	var receipt model.Redemption
	err := tx.Unscoped().Where(&model.Redemption{Key: key}).Take(&receipt).Error
	if err == nil {
		if receipt.UsedUserId != id || receipt.Status != common.RedemptionCodeStatusUsed {
			r.Status = "conflict"
		}
		return nil
	}
	if !errors.Is(err, gorm.ErrRecordNotFound) {
		return errDB
	}
	// 单位来自网关的生效选项；原生普发同时启用时拒绝叠加两份注册奖励。
	var opts []model.Option
	if err := tx.Where(map[string]interface{}{"key": []string{"QuotaPerUnit", "QuotaForNewUser"}}).Find(&opts).Error; err != nil {
		return errDB
	}
	rate := fmt.Sprint(common.QuotaPerUnit)
	for _, opt := range opts {
		if opt.Key == "QuotaPerUnit" {
			rate = opt.Value
		}
		if opt.Key == "QuotaForNewUser" && opt.Value != "0" {
			return errProvider
		}
	}
	amount, ok := new(big.Rat).SetString(rate)
	if !ok || !amount.IsInt() || amount.Sign() <= 0 || !amount.Num().IsInt64() {
		return errProvider
	}
	units := int(amount.Num().Int64())
	if !apply {
		r.Status = "missing"
		return nil
	}
	now := time.Now().Unix()
	receipt = model.Redemption{Key: key, Name: "统一注册赠额 $1", Status: common.RedemptionCodeStatusUsed, Quota: units, UsedUserId: id, CreatedTime: now, RedeemedTime: now}
	if err := tx.Create(&receipt).Error; err != nil {
		return errDB
	}
	upd := tx.Model(&model.User{}).Where("id = ? AND status = ?", id, common.UserStatusEnabled).UpdateColumn("quota", gorm.Expr("quota + ?", units))
	if upd.Error != nil || upd.RowsAffected != 1 {
		return errDB
	}
	r.Status = "created"
	return nil
}

func provision(db *gorm.DB, p profile, apply, signup bool) (result, error) {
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
			r.userID = existing.Id
			if signup {
				return signupCredit(tx, p, existing.Id, apply, &r)
			}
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
		// 建号本身不签发会话，也不发邀请奖励；只有新版已激活注册任务才另记赠券。
		// 原生插入保持普通用户及默认组；基础余额必须为零，再按受信任务决定是否赠额。
		displayName := p.DisplayName
		if displayName == "" {
			displayName = p.Username
		} // 旧补号命令仍只提供用户名。
		user := model.User{Username: p.Username, DisplayName: displayName, Email: p.Email,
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
		r.userID = user.Id
		if signup {
			return signupCredit(tx, p, user.Id, apply, &r)
		}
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
	signup := len(args) > 0 && args[0] == "--signup-credit"
	if signup {
		args = args[1:]
	}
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
	// 私有命令复用网关自己的缓存失效入口；重试仅刷新对应钱包，不重复加额。
	if signup && apply {
		common.RedisEnabled = getEnv("REDIS_CONN_STRING") != ""
		if common.RedisEnabled {
			opt, err := redis.ParseURL(getEnv("REDIS_CONN_STRING"))
			if err != nil {
				return errProvider
			}
			opt.MaxRetries = -1
			opt.DialTimeout, opt.ReadTimeout, opt.WriteTimeout = 2*time.Second, 2*time.Second, 2*time.Second
			common.RDB = redis.NewClient(opt)
			defer common.RDB.Close()
		}
	}
	r, err := provision(db.WithContext(ctx), p, apply, signup)
	if err != nil {
		return err
	}
	if signup && apply && r.userID > 0 && r.Status != "conflict" {
		if err := model.InvalidateUserCache(r.userID); err != nil {
			return errDB
		}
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
