"""Give the site's script and style files a new address stamp (?v=) in index.html and methodology.html.

GitHub Pages lets browsers keep each file for 10 minutes, so a changed file needs a new address. The page modules in
assets/js/ import one another by plain relative paths; the import map in index.html gives each a stamped address.
Run after any change to assets/js/*.js or assets/style.css:  python scripts/stamp_assets.py [stamp]
"""
import datetime
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def main():
    stamp = sys.argv[1] if len(sys.argv) > 1 else datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H%M')
    mods = sorted(p.name for p in (ROOT / 'assets' / 'js').glob('*.js'))
    imap = {'imports': {f'./assets/js/{m}': f'./assets/js/{m}?v={stamp}' for m in mods}}
    block = '<script type="importmap">' + json.dumps(imap, separators=(',', ':')) + '</script>'
    for name in ('index.html', 'methodology.html'):
        path = ROOT / name
        text = path.read_text()
        text = re.sub(r'(assets/(?:style\.css|foundation\.css|judges\.css|method\.css|js/main\.js|app\.js))\?v=[\w:-]+', rf'\1?v={stamp}', text)
        if name == 'index.html':
            text = re.sub(r'<script type="importmap">.*?</script>', lambda _: block, text, flags=re.S)
        path.write_text(text)
    print('stamp', stamp, '-', len(mods), 'modules')


if __name__ == '__main__':
    main()
