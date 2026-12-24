import pytest

from ozagia.index.js_bindings import parse
from ozagia.index.js_strict import strict_projection

pytest.importorskip("tree_sitter_typescript")
pytest.importorskip("tree_sitter")


def project(prefix, suffix=b"", stmt=b"(function(a){a();})(x);"):
    root = parse(prefix + stmt + suffix).root_node
    return strict_projection(root, len(prefix), len(prefix) + len(stmt))


def test_wrapper_directive():
    result = project(b"(function(){'use strict';", b"})();")
    assert result == b'(function(a){"use strict";a();})(x);'
    assert project(b'/* prefix */ "use strict";') == result


def test_non_directives():
    assert project(b"doWork();'use strict';") is None
    assert project(b"if(x){'use strict';", b"}") is None
    assert project(b"function f(){'use strict';}") is None
    assert project(b"'use strict';", stmt=b"(function(a=1){a();})(x);") is None
    assert project(b"'use strict';", stmt=b"(function(a){'use strict';a();})(x);") is None
