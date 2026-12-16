package main

import (
	"crypto/sha256"
	"crypto/subtle"
	"embed"
	"encoding/hex"
	"encoding/json"
	"io"
	"net/http"
	"os"
	"strconv"
	"time"
)

//go:embed console/*
var consoleFiles embed.FS

func (m *manager) consoleRoutes() http.Handler {
	ui := http.NewServeMux()
	ui.Handle("GET /console/", http.FileServer(http.FS(consoleFiles)))
	api := http.NewServeMux()
	api.HandleFunc("GET /console/api/turns", m.recent)
	api.HandleFunc("GET /console/api/turns/{id}", m.detail)
	api.HandleFunc("GET /console/api/turns/{id}/events", m.events)
	ui.Handle("GET /console/api/", http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if subtle.ConstantTimeCompare([]byte(r.Header.Get("Authorization")), []byte("Bearer "+m.viewToken)) != 1 {
			respond(w, 401, "unauthorized")
			return
		}
		api.ServeHTTP(w, r)
	}))
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("Referrer-Policy", "no-referrer")
		ui.ServeHTTP(w, r)
	})
}

type summary struct {
	turn
	Prompt  string `json:"prompt"`
	Started string `json:"started"`
	Cursor  int64  `json:"cursor"`
}

func (m *manager) recent(w http.ResponseWriter, r *http.Request) {
	cursor, err := strconv.ParseInt(r.URL.Query().Get("before"), 10, 64)
	if r.URL.Query().Has("before") && (err != nil || cursor <= 0) {
		respond(w, 400, "invalid cursor")
		return
	}
	rows, err := m.store.db.Query(`SELECT t.id,t.workspace,t.status,t.cancel_requested,t.conversation,
        substr(t.prompt,1,128),e.observed_at,e.seq FROM turns t JOIN events e ON e.turn_id=t.id
        WHERE e.kind='accepted' AND (?=0 OR e.seq<?) ORDER BY e.seq DESC LIMIT 50`, cursor, cursor)
	if err != nil {
		managerError(w, err)
		return
	}
	defer rows.Close()
	items := []summary{}
	for rows.Next() {
		var s summary
		if err := rows.Scan(&s.ID, &s.Workspace, &s.Status, &s.Cancel, &s.Conversation, &s.Prompt, &s.Started, &s.Cursor); err != nil {
			managerError(w, err)
			return
		}
		items = append(items, s)
	}
	if err := rows.Err(); err != nil {
		managerError(w, err)
		return
	}
	respond(w, 200, items)
}

func (m *manager) detail(w http.ResponseWriter, r *http.Request) {
	t, err := m.store.get(r.PathValue("id"))
	if err != nil {
		managerError(w, err)
		return
	}
	var report string
	if err = m.store.db.QueryRow(`SELECT COALESCE((SELECT report FROM reviews WHERE turn_id=?),'null')`, t.ID).Scan(&report); err != nil {
		managerError(w, err)
		return
	}
	respond(w, 200, struct {
		turn
		Prompt string          `json:"prompt"`
		Review json.RawMessage `json:"review"`
	}{t, t.Text, json.RawMessage(report)})
}

// A local operator attaches one immutable test record. Never execute uploaded content.
type review struct {
	Target   string `json:"target"`
	Before   string `json:"before"`
	After    string `json:"after"`
	Exit     *int   `json:"exit"`
	Patch    string `json:"patch"`
	Digest   string `json:"digest"`
	Recorded string `json:"recorded"`
}

func (m *manager) saveReview(w http.ResponseWriter, r *http.Request) {
	var v review
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 512<<10))
	dec.DisallowUnknownFields()
	if dec.Decode(&v) != nil || dec.Decode(new(any)) != io.EOF || v.Exit == nil ||
		v.Target == "" || v.Before == "" || v.After == "" || len(v.Digest) != 64 {
		respond(w, 400, "invalid review")
		return
	}
	t, err := m.store.get(r.PathValue("id"))
	if err != nil {
		managerError(w, err)
		return
	}
	if t.Status != "completed" || !matchesFile(m.workspaces[t.Workspace].path, v.Target, v.Digest) {
		respond(w, 409, "turn not completed or workspace file differs from tested file")
		return
	}
	v.Recorded = time.Now().UTC().Format(time.RFC3339Nano)
	data, err := json.Marshal(v)
	if err != nil {
		managerError(w, err)
		return
	}
	result, err := m.store.db.Exec(`INSERT OR IGNORE INTO reviews(turn_id,report)
        SELECT id,? FROM turns WHERE id=? AND status='completed'
        AND id=(SELECT e.turn_id FROM events e JOIN turns t ON e.turn_id=t.id
            WHERE t.workspace=? AND e.kind='accepted' ORDER BY e.seq DESC LIMIT 1)`, string(data), t.ID, t.Workspace)
	if err != nil {
		managerError(w, err)
		return
	}
	n, err := result.RowsAffected()
	if err != nil {
		managerError(w, err)
		return
	}
	if n != 1 {
		respond(w, 409, "review already recorded or superseded by a newer turn")
		return
	}
	respond(w, 201, v)
}

func matchesFile(workspace, name, digest string) bool {
	f, err := os.OpenInRoot(workspace, name)
	if err != nil {
		return false
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Size() > 16<<20 {
		return false
	}
	h := sha256.New()
	n, err := io.Copy(h, io.LimitReader(f, (16<<20)+1))
	return err == nil && n == info.Size() && hex.EncodeToString(h.Sum(nil)) == digest
}
