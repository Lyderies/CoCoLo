package main

import (
	"fmt"
	"image/color"
	"strconv"
	"strings"

	"charm.land/lipgloss/v2"
)

// Brand tokens (the only place colour literals may appear).
const (
	hexNavy   = "#0B1F3B"
	hexBlue   = "#1688E8"
	hexCyan   = "#12D8F6"
	hexCoral  = "#FF952E"
	hexViolet = "#8B53E8"
	hexGreen  = "#32B56A"
	hexCream  = "#FFF5E1"
	// Darker variants for light backgrounds (readable on cream/white).
	hexBlueDk   = "#0B5FA8"
	hexCyanDk   = "#08758A"
	hexCoralDk  = "#B35A00"
	hexVioletDk = "#5E2FB8"
	hexGreenDk  = "#1E7A44"
	hexRed      = "#E5484D"
	hexRedDk    = "#B3262B"
	// Neutrals for body text, secondary text, borders and the selected-row tint.
	hexGreyLt = "#5B6573"
	hexGreyDk = "#9AA6B8"
	hexTintLt = "#E3EEF9"
	hexTintDk = "#183150"
	// Navy accent lifted for dark backgrounds so it stays visible.
	hexNavyLift = "#4A6FA5"
)

// Theme holds every style the screens use. Meanings:
// violet = orchestrator, cyan = model work/data, blue = navigation/primary action,
// coral = attention, green = verified success only, brand colours are accents only (headers, labels, markers, selected row).
type Theme struct {
	NoColor                      bool
	IsDark                       bool
	Header                       lipgloss.Style // navy band
	Tagline                      lipgloss.Style
	Orch                         lipgloss.Style // violet
	Model                        lipgloss.Style // cyan
	Nav                          lipgloss.Style // blue
	Attn                         lipgloss.Style // coral
	Verified                     lipgloss.Style // green
	Danger                       lipgloss.Style // red
	Dim                          lipgloss.Style
	Rule                         lipgloss.Style
	Select                       lipgloss.Style
	Text                         lipgloss.Style // soft neutral: body and conversation text
	Muted                        lipgloss.Style // dim neutral: secondary text and borders
	Kea                          lipgloss.Style // bird accent: coral/green, you and the conversation
	Kotare                       lipgloss.Style // bird accent: cyan/blue, model work and units
	Tui                          lipgloss.Style // bird accent: violet/navy, the orchestrator
	PillKea, PillKotare, PillTui lipgloss.Style // filled title pills
	PillRun, PillDone, PillWait  lipgloss.Style // filled state pills
	Bar                          lipgloss.Style // selected-row left bar
}

func NewTheme(isDark, noColor bool) Theme {
	t := Theme{NoColor: noColor, IsDark: isDark}
	plain := lipgloss.NewStyle()
	if noColor {
		b := plain.Bold(true)
		t.Header, t.Tagline, t.Orch, t.Model, t.Nav = b, plain, b, plain, b
		t.Attn, t.Verified, t.Danger = b, plain, b
		t.Dim, t.Rule, t.Text, t.Muted = plain, plain, plain, plain
		t.Select = plain.Reverse(true)
		t.Kea, t.Kotare, t.Tui, t.Bar = plain, plain, plain, plain
		t.PillKea, t.PillKotare, t.PillTui = b, b, b
		t.PillRun, t.PillDone, t.PillWait = b, b, b
		return t
	}
	ld := lipgloss.LightDark(isDark)
	c := func(light, dark string) color.Color { return ld(lipgloss.Color(light), lipgloss.Color(dark)) }
	fg := func(l, d string) lipgloss.Style { return plain.Foreground(c(l, d)) }
	t.Header = plain.Bold(true).Foreground(c(hexBlueDk, hexBlue))
	t.Tagline = fg(hexCoralDk, hexCoral)
	t.Orch = fg(hexVioletDk, hexViolet)
	t.Model = fg(hexCyanDk, hexCyan)
	t.Nav = fg(hexBlueDk, hexBlue)
	t.Attn = fg(hexCoralDk, hexCoral).Bold(true)
	t.Verified = fg(hexGreenDk, hexGreen)
	t.Danger = fg(hexRedDk, hexRed).Bold(true)
	t.Text = fg(hexNavy, hexCream)
	t.Muted = fg(hexGreyLt, hexGreyDk)
	t.Dim = t.Muted
	t.Rule = t.Muted
	t.Select = plain.Bold(true).Foreground(c(hexNavy, hexCream)).Background(c(hexTintLt, hexTintDk))
	t.Kea = fg(hexCoralDk, hexCoral).Bold(true)
	t.Kotare = fg(hexCyanDk, hexCyan).Bold(true)
	t.Tui = fg(hexVioletDk, hexViolet).Bold(true)
	pill := func(bg, fgc string) lipgloss.Style {
		return plain.Bold(true).Foreground(lipgloss.Color(fgc)).Background(lipgloss.Color(bg))
	}
	t.PillKea, t.PillKotare, t.PillTui = pill(hexCoral, hexNavy), pill(hexCyan, hexNavy), pill(hexViolet, hexCream)
	t.PillRun, t.PillDone, t.PillWait = pill(hexCyan, hexNavy), pill(hexGreen, hexNavy), pill(hexCoral, hexNavy)
	t.Bar = plain.Bold(true).Foreground(lipgloss.Color(hexCyan)).Background(c(hexTintLt, hexTintDk))
	return t
}

// Pill returns the text for a filled pill; brackets stand in when colour is off.
func (t Theme) Pill(label string) string {
	if t.NoColor {
		return "[" + label + "]"
	}
	return " " + label + " "
}

func rgb(h string) (int, int, int) {
	v, _ := strconv.ParseUint(strings.TrimPrefix(h, "#"), 16, 32)
	return int(v >> 16), int(v >> 8 & 255), int(v & 255)
}

func lerp(a, b string, f float64) string {
	r1, g1, b1 := rgb(a)
	r2, g2, b2 := rgb(b)
	m := func(x, y int) int { return x + int(float64(y-x)*f) }
	return fmt.Sprintf("#%02X%02X%02X", m(r1, r2), m(g1, g2), m(b1, b2))
}

var glyphC = []string{"▄▀▀▀", "█   ", "▀▄▄▄"}
var glyphL = []string{"█   ", "█   ", "█▄▄▄"}
var glyphO = []string{"    ", "▄▀▀▄", "▀▄▄▀"}

// Wordmark draws "CoCoLo": each syllable in its bird's colour (Co = kea,
// Co = kotare, Lo = tui), big (3 rows) or small (1 line). Plain bold without colour.
func (t Theme) Wordmark(big bool) []string {
	navy := hexNavy
	if t.IsDark {
		navy = hexNavyLift
	}
	type syl struct {
		first  []string
		letter string
		a, b   string
	}
	syls := []syl{{glyphC, "C", hexCoral, hexGreen}, {glyphC, "C", hexCyan, hexBlue}, {glyphL, "L", hexViolet, navy}}
	st := func(hex string) lipgloss.Style { return lipgloss.NewStyle().Bold(true).Foreground(lipgloss.Color(hex)) }
	bold := lipgloss.NewStyle().Bold(true)
	if !big {
		var sb strings.Builder
		for _, s := range syls {
			if t.NoColor {
				sb.WriteString(bold.Render(s.letter + "o"))
			} else {
				sb.WriteString(st(s.a).Render(s.letter) + st(s.b).Render("o"))
			}
		}
		return []string{sb.String()}
	}
	rows := make([]string, 3)
	for r := range rows {
		var sb strings.Builder
		for i, s := range syls {
			if i > 0 {
				sb.WriteString("  ")
			}
			if t.NoColor {
				sb.WriteString(bold.Render(s.first[r] + " " + glyphO[r]))
			} else {
				sb.WriteString(st(s.a).Render(s.first[r]) + " " + st(s.b).Render(glyphO[r]))
			}
		}
		rows[r] = sb.String()
	}
	return rows
}

// Underline is an orange-to-cyan rule (plain thin rule without colour).
func (t Theme) Underline(w int) string {
	if t.NoColor || w < 2 {
		return strings.Repeat("─", max(0, w))
	}
	var sb strings.Builder
	for i := 0; i < w; i++ {
		hex := lerp(hexCoral, hexCyan, float64(i)/float64(w-1))
		sb.WriteString(lipgloss.NewStyle().Foreground(lipgloss.Color(hex)).Render("━"))
	}
	return sb.String()
}

// ContextStyle: green under 150k, amber 150-250k, red over 250k; label always shown too.
func (t Theme) ContextStyle(tokens int) (lipgloss.Style, string) {
	switch {
	case tokens > 250000:
		return t.Danger, "HIGH"
	case tokens >= 150000:
		return t.Attn, "WARN"
	default:
		return t.Verified, "ok"
	}
}
