"""Themes. 'shrk' is the house theme, taken from the mascot: deep-sea navy,
light-blue body, white belly and salmon cheeks. Textual's built-ins are
offered too."""

from __future__ import annotations

from textual.theme import Theme

# Mascot palette, shared by the logo, gradients and themes.
NAVY = "#2A4E6D"
BODY = "#AEDAF0"
FIN = "#A5C3EB"
BELLY = "#F0F5F8"
GILL = "#6C7D9B"
CHEEK = "#FAAA9B"

# Kept for the optional kitten mascot.
PINK = "#F7A8C8"
BLUE = "#6FB3F2"

SHRK = Theme(
    name="shrk",
    primary=BODY,
    secondary=CHEEK,
    accent=FIN,
    warning="#F5D08A",
    error="#FF8A80",
    success="#8EE3C8",
    foreground="#E8F1F7",
    background="#0D1823",
    surface="#13212F",
    panel="#1B2E40",
    dark=True,
    variables={
        "block-cursor-text-style": "none",
        "footer-key-foreground": BODY,
        "input-selection-background": f"{BODY} 30%",
    },
)

SHRK_LIGHT = Theme(
    name="shrk-light",
    primary="#2F6F9C",
    secondary="#E0735F",
    accent="#5B7FC4",
    warning="#B7791F",
    error="#C53030",
    success="#2F855A",
    foreground="#1E3447",
    background=BELLY,
    surface="#E4EEF5",
    panel="#D3E4EF",
    dark=False,
    variables={"footer-key-foreground": "#2F6F9C"},
)

SHRK_REEF = Theme(
    name="shrk-reef",
    primary=CHEEK,
    secondary=BODY,
    accent=FIN,
    warning="#F5D08A",
    error="#FF8A80",
    success="#8EE3C8",
    foreground="#F2EDEA",
    background="#101A24",
    surface="#172532",
    panel="#203345",
    dark=True,
    variables={"footer-key-foreground": CHEEK},
)

CUSTOM_THEMES = [SHRK, SHRK_LIGHT, SHRK_REEF]

# Theme names from earlier versions of the app.
OLD_THEME_NAMES = {
    "claudegpt": "shrk",
    "claudegpt-light": "shrk-light",
    "claudegpt-midnight": "shrk",
    "mew": "shrk",
    "mew-light": "shrk-light",
    "mew-sky": "shrk",
}

# Built-in Textual themes worth listing (filtered against what's available).
BUILTIN_PREFERRED = [
    "tokyo-night",
    "catppuccin-mocha",
    "catppuccin-latte",
    "dracula",
    "nord",
    "gruvbox",
    "rose-pine",
    "monokai",
    "solarized-light",
    "textual-dark",
    "textual-light",
]

CODE_THEMES = ["monokai", "dracula", "nord", "one-dark", "github-dark", "gruvbox-dark", "solarized-dark", "solarized-light", "friendly"]
