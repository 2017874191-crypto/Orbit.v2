package main

import (
	"crypto/sha256"
	"fmt"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestConsoleReview(t *testing.T) {
	root, work := t.TempDir(), t.TempDir()
	const owner = "owner-token-for-test"
	const viewer = "viewer-token-for-test"
	open := func() *manager {
		db, err := openStore(root, map[string]string{"alpha": work})
		if err != nil {
			t.Fatal(err)
		}
		return &manager{store: db, token: owner, viewToken: viewer, workspaces: map[string]*workspaceWorker{"alpha": {path: work}}}
	}
	m := open()
	handler := m.routes()
	call := func(method, path, key, body string, want int) string {
		t.Helper()
		r := httptest.NewRequest(method, path, strings.NewReader(body))
		r.Header.Set("Authorization", "Bearer "+key)
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		if w.Code != want {
			t.Fatalf("%s %s got %d, want %d: %s", method, path, w.Code, want, w.Body.String())
		}
		return w.Body.String()
	}
	item, _, err := m.store.admit(submission{"alpha", "session", "req", "repair"}, 1)
	if err != nil {
		t.Fatal(err)
	}
	reader := "/console/api/turns"
	task := reader + "/" + item.ID
	write := "/turns/" + item.ID + "/review"
	call("GET", "/console/", "", "", 200)
	call("GET", reader, "", "", 401)
	call("GET", task+"/events", owner, "", 401)
	call("POST", "/turns", viewer, "", 401)
	call("POST", "/turns/"+item.ID+"/cancel", viewer, "", 401)
	call("POST", write, viewer, "", 401)
	call("POST", task+"/review", viewer, "", 405)
	if !strings.Contains(call("GET", reader, viewer, "", 200), item.ID) {
		t.Fatal("missing task")
	}
	body := fmt.Sprintf(`{"target":"target.py","digest":"%x","before":"failed","after":"passed","exit":0,"patch":"+ok"}`, sha256.Sum256([]byte("ok")))
	call("POST", write, owner, body, 409)
	for _, kind := range []string{"dispatching", "running", "completed"} {
		if changed, err := m.store.record(item.ID, kind, nil); err != nil || !changed {
			t.Fatal(kind, err)
		}
	}
	call("POST", write, owner, body, 409)
	if err := os.WriteFile(filepath.Join(work, "target.py"), []byte("ok"), 0600); err != nil {
		t.Fatal(err)
	}
	call("POST", write, owner, body, 201)
	call("POST", write, owner, body, 409)
	if err := m.store.db.Close(); err != nil {
		t.Fatal(err)
	}
	m = open()
	defer m.store.db.Close()
	handler = m.routes()
	if !strings.Contains(call("GET", task, viewer, "", 200), `"after":"passed"`) {
		t.Fatal("missing review after restart")
	}
	history := call("GET", task+"/events?after=3", viewer, "", 200)
	if !strings.Contains(history, "completed") || strings.Contains(history, "passed") {
		t.Fatal(history)
	}
	// A matching digest alone must not let a later repair certify an older turn.
	finish := func(key string) string {
		t.Helper()
		turn, _, err := m.store.admit(submission{"alpha", "session", key, "repair"}, 1)
		if err != nil {
			t.Fatal(err)
		}
		for _, kind := range []string{"dispatching", "running", "completed"} {
			if changed, err := m.store.record(turn.ID, kind, nil); err != nil || !changed {
				t.Fatal(kind, err)
			}
		}
		return turn.ID
	}
	stale := finish("second")
	latest := finish("third")
	call("POST", "/turns/"+stale+"/review", owner, body, 409)
	failing := strings.NewReplacer(`"exit":0`, `"exit":1`, "passed", "failed").Replace(body)
	call("POST", "/turns/"+latest+"/review", owner, failing, 201)
	detail := call("GET", reader+"/"+latest, viewer, "", 200)
	if !strings.Contains(detail, `"status":"completed"`) || !strings.Contains(detail, `"exit":1`) {
		t.Fatal(detail)
	}
}
