"""Design theme and palette tokens for Liquidity Meter (Portfolio Sentinel).

Strict adherence to Fintech Modern Dark Mode specification:
- Background: #0E0F11
- Border: #23262B / #2B2F35
- Card Surface: #1F2226
- Accent Card: #2A2D33
- Text Primary: #F2F4F0
- Text Secondary: #8F96A0
- Brand Lime Green: #B8F55A (dark text: #10190A)
- Dark Green: #5E9E14
- Featured Card Gradient: 165deg from #244A1E via #13200F to #0E0F11 (border #2F4A25)
- Risk Levels:
  * Low (Thấp): #B8F55A (badge opacity 16%)
  * Medium (Trung bình): #F5C95A (badge opacity 16%)
  * High (Cao): #FF9A5C (badge opacity 16%)
  * Extreme (Rất cao): #FF6B6B (solid badge, dark text #10190A)
- Typography: Space Grotesk (headers, big metrics), Inter (body)
- Border Radius: Cards 16px, Buttons full pill (9999px, min-height 44px)
"""
from __future__ import annotations
from pathlib import Path
from base64 import b64encode
from functools import lru_cache
import streamlit as st

PALETTES = {
    "dark": {
        "canvas": "#0E0F11",
        "sidebar": "#0E0F11",
        "surface": "#1F2226",
        "surface-accent": "#2A2D33",
        "hover": "#2A2D33",
        "text": "#F2F4F0",
        "muted": "#8F96A0",
        "border": "#23262B",
        "border-light": "#2B2F35",
        "accent": "#B8F55A",
        "accent-dark": "#5E9E14",
        "text-on-accent": "#10190A",
        "risk-low": "#B8F55A",
        "risk-medium": "#F5C95A",
        "risk-high": "#FF9A5C",
        "risk-extreme": "#FF6B6B",
        "positive": "#B8F55A",
        "negative": "#FF6B6B",
        "warning": "#F5C95A",
        "grid": "#1A1D22",
    },
    "light": {
        "canvas": "#0E0F11",
        "sidebar": "#0E0F11",
        "surface": "#1F2226",
        "surface-accent": "#2A2D33",
        "hover": "#2A2D33",
        "text": "#F2F4F0",
        "muted": "#8F96A0",
        "border": "#23262B",
        "border-light": "#2B2F35",
        "accent": "#B8F55A",
        "accent-dark": "#5E9E14",
        "text-on-accent": "#10190A",
        "risk-low": "#B8F55A",
        "risk-medium": "#F5C95A",
        "risk-high": "#FF9A5C",
        "risk-extreme": "#FF6B6B",
        "positive": "#B8F55A",
        "negative": "#FF6B6B",
        "warning": "#F5C95A",
        "grid": "#1A1D22",
    },
}


def palette() -> dict[str, str]:
    """Get color palette for current session (fixed strictly to Fintech Dark Mode)."""
    return PALETTES["dark"]


@lru_cache(maxsize=1)
def font_styles():
    """Bundle both OFL fonts in the stylesheet for offline Streamlit sessions."""
    styles = []
    for family, stem in [("Inter", "inter"), ("Space Grotesk", "spacegrotesk")]:
        font = Path(__file__).parent / "fonts" / (stem + ".woff2")
        encoded = b64encode(font.read_bytes()).decode("ascii")
        styles.append(f"@font-face{{font-family:'{family}';font-style:normal;font-weight:300 700;font-display:swap;src:url(data:font/woff2;base64,{encoded}) format('woff2')}}")
    return "".join(styles)


def apply_theme() -> None:
    """Inject theme variables and CSS stylesheet into Streamlit app."""
    p = palette()
    tokens = {
        "canvas": p["canvas"],
        "sidebar": p["sidebar"],
        "surface": p["surface"],
        "surface-accent": p["surface-accent"],
        "surface-solid": p["surface"],
        "surface-hover": p["hover"],
        "surface-active": p["hover"],
        "text-primary": p["text"],
        "text-secondary": p["muted"],
        "text-muted": p["muted"],
        "border": p["border"],
        "border-light": p["border-light"],
        "accent": p["accent"],
        "accent-dark": p["accent-dark"],
        "text-on-accent": p["text-on-accent"],
        "risk-low": p["risk-low"],
        "risk-medium": p["risk-medium"],
        "risk-high": p["risk-high"],
        "risk-extreme": p["risk-extreme"],
        "positive": p["positive"],
        "negative": p["negative"],
        "warning": p["warning"],
        "comparison": "#FF9A5C",
    }
    variables = ";".join(f"--sentinel-{k}:{v}" for k, v in tokens.items())
    css_file = Path(__file__).parent / "styles.css"
    css_content = css_file.read_text(encoding="utf-8") if css_file.exists() else ""
    color_scheme = "dark"
    st.markdown(
        f"<style>:root{{{variables};color-scheme:{color_scheme};}}{font_styles()}{css_content}</style>",
        unsafe_allow_html=True,
    )


def render_theme_switch() -> None:
    """Theme switch disabled per user request (strict fintech dark mode)."""
    pass
