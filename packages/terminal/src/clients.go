package main

import "time"

// The catalogue and live checks belong to core. This renderer never infers a range from a provider name.
func clientCheckLines(res map[string]any) []string {
	rows := asList(res["clients"])
	if len(rows) == 0 {
		return []string{"Clients: unknown. Run check-client from the owner terminal."}
	}
	date := "unknown date"
	stamp := num(res["checked_at"], 0)
	if stamp > 0 && stamp < 253402300800 {
		date = time.Unix(int64(stamp), 0).UTC().Format("2006-01-02 15:04:05 UTC")
	}
	lines := []string{"Recorded client checks (last owner run " + date + "):"}
	for _, value := range rows {
		row := asMap(value)
		label := clean(unknownText(str(row["label"])))
		version := clean(unknownText(str(row["version"])))
		lines = append(lines, label+" "+version+": "+clean(unknownText(str(asMap(row["range"])["message"]))))
		if fingerprint := clean(str(row["executable_sha256"])); fingerprint != "" {
			lines = append(lines, "  Executable SHA-256: "+fingerprint)
		}
		if message := clean(str(row["message"])); message != "" {
			lines = append(lines, "  "+message)
		}
		for _, check := range []struct{ id, label string }{{"launch", "launch"}, {"result_schema", "result schema"}, {"containment", "containment"}, {"frames", "frames"}} {
			matches := []map[string]any{}
			for _, item := range asList(row["checks"]) {
				c := asMap(item)
				if c["name"] == check.id {
					matches = append(matches, c)
				}
			}
			text := check.label + ": unknown"
			if len(matches) == 1 {
				c := matches[0]
				status := str(c["status"])
				if status == "passed" || status == "failed" {
					text = check.label + ": " + status + " · " + clean(str(c["message"]))
				}
			}
			lines = append(lines, "  "+text)
		}
	}
	return redactMoneyLines(lines)
}
