"""Brand token contract: semantic tokens only, WCAG contrast, no gradients/glow."""
import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / 'crewus/web'


def themes():
    css = (WEB / 'tokens.css').read_text()
    blocks, shared = {}, {}
    for selector, body in re.findall(r'([^{}]+)\{([^{}]*)\}', re.sub(r'/\*.*?\*/', '', css, flags=re.S)):
        tokens = dict(re.findall(r'--([\w-]+):\s*([^;]+);', body))
        if 'data-theme=light' in selector:
            blocks['light'] = tokens
        elif 'data-theme=dark' in selector:
            blocks['dark'] = tokens
        elif selector.strip() == ':root':
            shared.update(tokens)
    blocks['dark'] = {**shared, **blocks['dark']}
    blocks['light'] = {**blocks['dark'], **blocks['light']}
    return blocks


def ratio(a, b):
    def lum(h):
        c = [int(h.lstrip('#')[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        c = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class TokenTests(unittest.TestCase):
    def test_confirmed_brand_values(self):
        t = themes()
        self.assertEqual(t['dark']['brand-power-blue'], '#00B4FF')
        expected_dark = {'color-sidebar': '#141414', 'color-bg': '#181818', 'color-surface': '#242424', 'color-divider': '#363636',
                         'color-text': '#F5F5F5', 'color-text-secondary': '#A0A0A0', 'color-accent': '#00B4FF'}
        expected_light = {'color-bg': '#FFFFFF', 'color-surface': '#F7F7F7', 'color-divider': '#EAEAEA', 'color-text': '#181818',
                          'color-text-secondary': '#737373', 'color-accent': '#00B4FF'}
        for k, v in expected_dark.items():
            self.assertEqual(t['dark'][k], v, k)
        for k, v in expected_light.items():
            self.assertEqual(t['light'][k], v, k)

    def test_layout_and_type_scale(self):
        t = themes()['dark']
        self.assertEqual([t[f'space-{n}'] for n in (1, 2, 3, 4, 6, 8, 10, 12)], ['4px', '8px', '12px', '16px', '24px', '32px', '40px', '48px'])
        self.assertEqual(t['content-max'], '1200px')
        self.assertEqual((t['fs-page'], t['fw-page'], t['fs-section'], t['fw-section'], t['fs-card'], t['fw-card']), ('28px', '700', '20px', '600', '16px', '600'))
        self.assertEqual((t['fs-body'], t['fs-small'], t['ls-ko']), ('16px', '14px', '0.05em'))
        self.assertEqual(t['control-h'], '44px')

    def test_contrast(self):
        for name, t in themes().items():
            for bg in ('color-bg', 'color-surface'):
                self.assertGreaterEqual(ratio(t['color-text'], t[bg]), 7, (name, bg))
                self.assertGreaterEqual(ratio(t['color-accent-text'], t[bg]), 4.5, (name, bg, 'accent text'))
                self.assertGreaterEqual(ratio(t['color-accent-border'], t[bg]), 3, (name, bg, 'focus/selected'))
                self.assertGreaterEqual(ratio(t['color-border-strong'], t[bg]), 3, (name, bg, 'functional border'))
                self.assertGreaterEqual(ratio(t['color-danger-text'], t[bg]), 4.5, (name, bg, 'danger'))
                self.assertGreaterEqual(ratio(t['color-success-text'], t[bg]), 4.5, (name, bg, 'success'))
            self.assertGreaterEqual(ratio(t['color-text-secondary'], t['color-bg']), 4.5, name)
            self.assertGreaterEqual(ratio(t['color-text-secondary-on-surface'], t['color-surface']), 4.5, name)
            self.assertGreaterEqual(ratio(t['color-on-accent'], t['color-accent']), 4.5, (name, 'text on Power Blue'))
        self.assertLess(ratio('#FFFFFF', '#00B4FF'), 4.5)  # why on-accent is dark, documented

    def test_components_use_semantic_tokens_without_effects(self):
        css = (WEB / 'app.css').read_text()
        self.assertNotRegex(css, r'(?i)gradient|box-shadow|text-shadow|filter:\s*drop-shadow|glow')
        raw = set(re.findall(r'#[0-9A-Fa-f]{3,6}\b', re.sub(r'/\*.*?\*/', '', css, flags=re.S)))
        self.assertLessEqual(raw, {'#000'})  # only the letterbox behind video
        html = (WEB / 'index.html').read_text()
        self.assertIn('data-theme="dark"', html)
        self.assertLess(html.index('/tokens.css'), html.index('/app.css'))


if __name__ == '__main__':
    unittest.main()
