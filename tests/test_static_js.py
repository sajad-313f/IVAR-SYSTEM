"""Guards against a broken interface file reaching users (one missing bracket in ui.js = a white screen)."""
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATIC = ROOT / 'ivar' / 'static'
JS_FILES = sorted(STATIC.glob('*.js')) + sorted((ROOT / 'vendor' / 'static').glob('*.js'))      # the system's pages and the code-issuing site's page


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
@pytest.mark.parametrize('path', JS_FILES, ids=lambda p: f'{p.parent.parent.name}/{p.name}')
def test_js_file_has_valid_syntax(path):
    r = subprocess.run(['node', '--check', str(path)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, f'{path.name} has a JavaScript syntax error:\n{r.stderr}'


def test_interface_files_are_listed():
    assert JS_FILES, 'no JavaScript files found in ivar/static'
    assert (STATIC / 'ui.js') in JS_FILES
