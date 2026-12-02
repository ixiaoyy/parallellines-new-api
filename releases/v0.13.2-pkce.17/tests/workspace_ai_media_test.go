package middleware

import (
	"bytes"
	"encoding/base64"
	"encoding/json"
	"image"
	"image/jpeg"
	"reflect"
	"testing"
)

func sampleJPEG(t *testing.T, w, h int) string {
	t.Helper()
	var b bytes.Buffer
	if err := jpeg.Encode(&b, image.NewRGBA(image.Rect(0, 0, w, h)), nil); err != nil {
		t.Fatal(err)
	}
	return workspaceJPEGPrefix + base64.StdEncoding.EncodeToString(b.Bytes())
}

func TestVisionModelAllowlistIsOptIn(t *testing.T) {
	t.Setenv("WORKSPACE_AI_VISION_MODELS", "")
	if got := workspaceVisionModels([]string{"paid"}); len(got) != 0 {
		t.Fatal(got)
	}
	t.Setenv("WORKSPACE_AI_VISION_MODELS", " paid , free, paid")
	if got := workspaceVisionModels([]string{"paid"}); !reflect.DeepEqual(got, []string{"paid"}) {
		t.Fatal(got)
	}
}

func TestImagePartsAreBoundedAndNeverFollowURLs(t *testing.T) {
	part := func(raw, extra string) json.RawMessage {
		return json.RawMessage(`[{"type":"text","text":"What color?"},{"type":"image_url","image_url":{"url":"` + raw + `"` + extra + `}}]`)
	}
	valid := part(sampleJPEG(t, 120, 80), "")
	if _, image, ok := workspaceCanonicalContent(valid, 8192, true); !ok || !image {
		t.Fatal("valid JPEG not accepted")
	}
	if _, _, ok := workspaceCanonicalContent(valid, 8192, false); ok {
		t.Fatal("text-only model accepted media")
	}
	for _, bad := range []json.RawMessage{
		part("https://example.invalid/image.jpg", ""),
		part("data:image/jpeg;base64,BAD", ""),
		part(sampleJPEG(t, 1601, 10), ""),
		part(sampleJPEG(t, 10, 10), `,"unexpected":true`),
		json.RawMessage(`[{"type":"image_url","image_url":{"url":"ignored"}}]`),
	} {
		if _, _, ok := workspaceCanonicalContent(bad, 8192, true); ok {
			t.Fatal("invalid image accepted")
		}
	}
	if value, media, ok := workspaceCanonicalContent(json.RawMessage(`"plain text"`), 20, false); !ok || media || string(value) != `"plain text"` {
		t.Fatal("existing text input changed")
	}
}
