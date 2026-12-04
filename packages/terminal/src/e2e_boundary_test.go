package main

// ONE-EXE U4 (fix round 1, M5): the command boundary (ONE-17). Only engine_client.go may build the engine's command or name a shell, an
// interpreter or a script. The check reads the Go syntax of every non-test file: every string literal (a constant concatenation is folded)
// and every process-launch call site. Prose for the owner may say "./setup.sh", but only the exact sentences listed here.

import (
	"go/ast"
	"go/parser"
	"go/token"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"testing"
)

// executableShape: a literal that names a shell or interpreter, a script, or a path to either. Word boundaries: "bash", "sh", "zsh",
// "python*", "setup.sh", any "*.sh", "./x", "-c".
var executableShape = regexp.MustCompile(`(^|[\s/=;|&"'` + "`" + `])(bash|sh|zsh|dash|ksh|python[0-9.]*|env|exec|eval)([\s;|&"'` + "`" + `]|$)|\.sh\b|(^|\s)\./|python|(^|\s)-c(\s|$)`)

// launchCalls are the process-launch functions: a package-qualified call whose name is here is a launch site.
var launchCalls = map[string]map[string]bool{
	"exec":    {"Command": true, "CommandContext": true},
	"syscall": {"Exec": true, "ForkExec": true, "StartProcess": true},
	"os":      {"StartProcess": true},
}

// shells and interpreters that no launch site outside the engine client may name as its program.
var forbiddenPrograms = regexp.MustCompile(`^(.*/)?(bash|sh|zsh|dash|ksh|python[0-9.]*|env)$|\.sh$|^\./`)

// proseAllowed are the identified owner-facing sentences outside engine_client.go that may contain executable-looking text.
// Each is shown to the owner as text; none is ever run.
var proseAllowed = map[string]bool{
	"This cocolo program is not from this CoCoLo folder. Nothing was changed. Use the matching download, or run ./setup.sh.": true,
	"Run ./setup.sh from the CoCoLo folder.": true,
	"Run ./setup.sh to check it.":            true,
	"To set one up, open a terminal in your CoCoLo folder and run: ./setup.sh /path/to/project":                                                     true,
	"The setup wizard is not configured. Start CoCoLo through the reviewed package launcher, or supply --setup-script with its full setup.sh path.": true,
	// F4-ONE (decisions 607, 834): updateUnknownText, the gate's refusal when the control project cannot be identified.
	"The control project identity could not be checked, so Update is closed here and nothing was changed. If this is not the control project, update it from the CoCoLo folder with ./setup.sh --update and this project's path; the control project updates only through a reviewed install.": true,
}

// launchSitesAllowed is the exact, reviewed set of launch sites outside engine_client.go: file -> count. The program of each is not a
// shell, an interpreter or a script (checked below); anything new has to be added here by a reviewer.
// windowLaunchAllowed are the literals of the "open a project window" command (launcher.go): the terminal runs ITSELF (its own program path,
// quoted) in a new window through the system shell; it never runs the engine, setup.sh or an interpreter there.
var windowLaunchAllowed = map[string]bool{"; exec ": true, "/bin/sh": true, "-c": true}

var launchSitesAllowed = map[string]int{"launcher.go": 3, "opener.go": 1, "viewer_settings.go": 1}

func foldString(e ast.Expr) (string, bool) {
	switch x := e.(type) {
	case *ast.BasicLit:
		if x.Kind == token.STRING {
			s, err := strconv.Unquote(x.Value)
			return s, err == nil
		}
	case *ast.BinaryExpr:
		if x.Op == token.ADD {
			l, lok := foldString(x.X)
			r, rok := foldString(x.Y)
			return l + r, lok && rok
		}
	case *ast.ParenExpr:
		return foldString(x.X)
	}
	return "", false
}

// boundaryProblems inspects one Go source text as a file OUTSIDE the engine client.
func boundaryProblems(name, src string) (problems []string, launchSites int) {
	fset := token.NewFileSet()
	f, err := parser.ParseFile(fset, name, src, parser.SkipObjectResolution)
	if err != nil {
		return []string{name + ": " + err.Error()}, 0
	}
	folded := map[ast.Node]bool{}
	allowed := map[string]bool{}
	if name == "launcher.go" {
		allowed = windowLaunchAllowed
	}
	ast.Inspect(f, func(n ast.Node) bool {
		switch x := n.(type) {
		case *ast.ImportSpec:
			return false
		case *ast.CallExpr:
			if sel, ok := x.Fun.(*ast.SelectorExpr); ok {
				if pkg, ok := sel.X.(*ast.Ident); ok && launchCalls[pkg.Name][sel.Sel.Name] {
					launchSites++
					prog := 0
					if sel.Sel.Name == "CommandContext" {
						prog = 1
					}
					if len(x.Args) > prog {
						if s, ok := foldString(x.Args[prog]); ok && !allowed[s] && forbiddenPrograms.MatchString(s) {
							problems = append(problems, fset.Position(x.Pos()).String()+": launches "+strconv.Quote(s)+" outside the engine client")
						}
						for _, a := range x.Args[prog+1:] { // a literal script or -c argument handed to any program
							if s, ok := foldString(a); ok && !allowed[s] && (forbiddenPrograms.MatchString(s) || s == "-c") {
								problems = append(problems, fset.Position(a.Pos()).String()+": launch argument "+strconv.Quote(s))
							}
						}
					}
				}
			}
		case *ast.BinaryExpr, *ast.BasicLit:
			if folded[n] {
				return false
			}
			if s, ok := foldString(n.(ast.Expr)); ok {
				markFolded(n, folded)
				if executableShape.MatchString(s) && !allowed[s] && !proseAllowed[s] && !isFileExtensionList(s) {
					problems = append(problems, fset.Position(n.Pos()).String()+": executable-looking string "+strconv.Quote(s)+" outside the engine client")
				}
				return false
			}
		}
		return true
	})
	return problems, launchSites
}

func isFileExtensionList(s string) bool { return s == ".sh" } // the opener's list of extensions that are never opened directly

func markFolded(n ast.Node, set map[ast.Node]bool) {
	ast.Inspect(n, func(c ast.Node) bool { set[c] = true; return true })
}

func TestE2ENoShellInterpreterOrScriptIsNamedOrLaunchedOutsideTheEngineClient(t *testing.T) {
	files, _ := filepath.Glob("*.go")
	sites := map[string]int{}
	for _, f := range files {
		if strings.HasSuffix(f, "_test.go") || f == "engine_client.go" {
			continue
		}
		body, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		problems, n := boundaryProblems(f, string(body))
		for _, p := range problems {
			t.Error(p)
		}
		if n > 0 {
			sites[f] = n
		}
	}
	for f, n := range sites {
		if launchSitesAllowed[f] != n {
			t.Errorf("%s has %d process-launch sites; the reviewed set allows %d", f, n, launchSitesAllowed[f])
		}
	}
	for f, n := range launchSitesAllowed {
		if sites[f] != n {
			t.Errorf("%s was reviewed for %d launch sites but has %d", f, n, sites[f])
		}
	}
}

// Bypasses that the check must catch (and prose it must allow).
func TestE2EBoundaryCheckCatchesBypasses(t *testing.T) {
	bad := map[string]string{
		"bash":          `package main; import "os/exec"; func f() { exec.Command("bash", "-c", "x") }`,
		"slash bash":    `package main; import "os/exec"; func f() { exec.Command("/bin/bash", "x") }`,
		"dot slash":     `package main; var s = "./setup.sh"`,
		"python -c":     `package main; var s = "python3 -c"`,
		"folded":        `package main; var s = "set" + "up.sh"`,
		"folded bash":   `package main; import "os/exec"; func f() { exec.Command("ba" + "sh") }`,
		"context shell": `package main; import ("context"; "os/exec"); func f() { exec.CommandContext(context.TODO(), "sh", "-c", "x") }`,
		"syscall exec":  `package main; import "syscall"; func f() { syscall.Exec("/bin/sh", nil, nil) }`,
		"script arg":    `package main; import "os/exec"; func f(p string) { exec.Command(p, "run.sh") }`,
		"prose + path":  `package main; var s = "run ./setup.sh now, as /usr/bin/python3 x"`,
		"env":           `package main; var s = "env python3"`,
		"raw string":    "package main\nvar s = `bash -c x`",
	}
	for name, src := range bad {
		if problems, _ := boundaryProblems("x.go", src); len(problems) == 0 {
			t.Errorf("%s: not caught: %s", name, src)
		}
	}
	for s := range proseAllowed {
		if problems, _ := boundaryProblems("x.go", "package main\nvar s = "+strconv.Quote(s)); len(problems) != 0 {
			t.Errorf("identified prose was refused: %v", problems)
		}
	}
	if problems, n := boundaryProblems("x.go", `package main; import "os/exec"; func f(n string) { exec.Command("open", n) }`); len(problems) != 0 || n != 1 {
		t.Errorf("an ordinary launch of a named program must pass and be counted: %v %d", problems, n)
	}
}
