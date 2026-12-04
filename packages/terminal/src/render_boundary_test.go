package main

import (
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"testing"
)

// TERM-17.L1: the checker itself must detect receiver collisions, non-m
// receivers, chained calls, import aliases, enumeration and deprecated ioutil.
func TestRound2RenderBoundaryAdversaries(t *testing.T) {
	for _, body := range []string{
		`import "os"; type A struct{}; type B struct{}; func (a A) Render(){ a.ask() }; func (a A) ask(){ os.ReadFile("x") }; func (b B) ask(){}`,
		`import "path/filepath"; type M struct{}; func (m M) Render(){ other:=m; other.paint() }; func (x M) paint(){ filepath.Glob("*") }`,
		`import old "io/ioutil"; type M struct{}; func (m M) Render(){ m.next().paint() };func(m M)next()M{return m};func(x M)paint(){old.ReadDir("x")}`,
		`import fp "path/filepath";func Render(){ fp.EvalSymlinks("x") }`,
		`import fs "io/fs";func Render(){ fs.ReadDir(nil,"x") }`,
	} {
		if got := renderBoundary(map[string]string{"case.go": "package main;" + body}); len(got) == 0 {
			t.Errorf("checker missed forbidden read in %s", body)
		}
	}
	if got := renderBoundary(map[string]string{"case.go": `package main;import "path/filepath";func Render(){filepath.Join("a","b")}`}); len(got) != 0 {
		t.Fatalf("pure path formatting rejected: %v", got)
	}
}
func TestRound2APIOnlyRendering(t *testing.T) {
	files, err := filepath.Glob("*.go")
	if err != nil {
		t.Fatal(err)
	}
	source := map[string]string{}
	for _, file := range files {
		if !strings.HasSuffix(file, "_test.go") {
			b, err := os.ReadFile(file)
			if err != nil {
				t.Fatal(err)
			}
			source[file] = string(b)
		}
	}
	for _, err := range renderBoundary(source) {
		t.Error(err)
	}
}

// This deliberately over-approximates method edges: every locally declared
// receiver with a matching selector is visited. Thus an alias or chained
// receiver cannot evade traversal, and same-name declarations never overwrite
// one another. Package calls are resolved through each file's import aliases.
func renderBoundary(source map[string]string) []string {
	type declaration struct {
		key     string
		fn      *ast.FuncDecl
		imports map[string]string
	}
	decls := map[string]declaration{}
	methods := map[string][]string{}
	functions := map[string][]string{}
	var roots, problems []string
	files := []string{}
	for file := range source {
		files = append(files, file)
	}
	sort.Strings(files)
	for _, file := range files {
		tree, err := parser.ParseFile(token.NewFileSet(), file, source[file], 0)
		if err != nil {
			return []string{err.Error()}
		}
		imports := map[string]string{}
		for _, imp := range tree.Imports {
			path, _ := strconv.Unquote(imp.Path.Value)
			alias := filepath.Base(path)
			if imp.Name != nil {
				alias = imp.Name.Name
			}
			if alias == "." {
				problems = append(problems, "TERM-17: dot import cannot be audited in "+file)
			}
			imports[alias] = path
		}
		for _, d := range tree.Decls {
			fn, ok := d.(*ast.FuncDecl)
			if !ok {
				continue
			}
			receiver := ""
			if fn.Recv != nil {
				receiver = fmt.Sprint(fn.Recv.List[0].Type)
			}
			key := file + ":" + receiver + ":" + fn.Name.Name
			decls[key] = declaration{key, fn, imports}
			if fn.Recv == nil {
				functions[fn.Name.Name] = append(functions[fn.Name.Name], key)
			} else {
				methods[fn.Name.Name] = append(methods[fn.Name.Name], key)
			}
			if fn.Name.Name == "Render" {
				roots = append(roots, key)
			}
		}
	}
	seen := map[string]bool{}
	var visit func(string)
	visit = func(key string) {
		if seen[key] {
			return
		}
		seen[key] = true
		d := decls[key]
		ast.Inspect(d.fn.Body, func(n ast.Node) bool {
			call, ok := n.(*ast.CallExpr)
			if !ok {
				return true
			}
			switch fn := call.Fun.(type) {
			case *ast.Ident:
				for _, next := range functions[fn.Name] {
					visit(next)
				}
			case *ast.SelectorExpr:
				if ident, ok := fn.X.(*ast.Ident); ok {
					if path, imported := d.imports[ident.Name]; imported {
						forbidden := path == "os" || path == "os/exec" || path == "syscall" || path == "io/ioutil" || path == "io/fs" || path == "net" || strings.HasPrefix(path, "net/")
						if path == "path/filepath" {
							switch fn.Sel.Name {
							case "Glob", "EvalSymlinks", "Walk", "WalkDir":
								forbidden = true
							}
						}
						if forbidden {
							problems = append(problems, fmt.Sprintf("TERM-17: rendering reaches %s.%s via %s", path, fn.Sel.Name, key))
						}
						return true
					}
				}
				for _, next := range methods[fn.Sel.Name] {
					visit(next)
				}
			}
			return true
		})
	}
	for _, key := range roots {
		visit(key)
	}
	return problems
}
