"""An Act that is a whole Code title ("the Internal Revenue Code of 1986" is title 26) resolves to that title, read
from the index: the title's heading and its own notes. Synthetic placeholder text only."""
import importlib.util
import zipfile
from pathlib import Path

import pytest

from ramseyer.data.index import Index
from ramseyer.data.indexer import Indexer
from ramseyer.parse.ir import Target
from ramseyer.resolve.resolver import Resolver

_spec = importlib.util.spec_from_file_location("synthetic", Path(__file__).parents[2] / "redteam" / "synthetic.py")
synthetic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(synthetic)


def t97() -> str:
    s = "/us/usc/t97/s5"
    sec = (f'<section identifier="{s}"><num value="5">§ 5.</num><heading> Lorem rate</heading>'
           + synthetic.sub(s, "a", "Rate.—", "The rate is 3 percent.") + '</section>')
    return (f'<?xml version="1.0" encoding="UTF-8"?><uscDoc xmlns="{synthetic.NS}" identifier="/us/usc/t97"><meta>'
            '<docPublicationName>Online@1-1</docPublicationName></meta><main><title identifier="/us/usc/t97">'
            '<num value="97">Title 97—</num><heading>LOREM CODE</heading><notes><note topic="miscellaneous">'
            '<heading>References</heading><p>Any reference to the Lorem Code of 2030 is to this title.</p></note>'
            f'</notes>{sec}</title></main></uscDoc>')


@pytest.fixture(scope="module")
def resolver(tmp_path_factory):
    d = tmp_path_factory.mktemp("titleact")
    z = d / "1-1.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("usc97.xml", t97())
        zf.writestr("usc98.xml", synthetic.t98())
    ix = Indexer(d / "s.sqlite")
    ix.mark_complete(ix.load_release_point(z, "1-1", None, "synthetic", log=lambda s: None))
    return Resolver(Index(d / "s.sqlite", "1-1"), {}, {})


def act(name, section="5", path=("(a)",)):
    return Target(kind="act", cite_raw=f"Section {section} of the {name}", section=section, act=name, path=list(path))


def test_named_title_act_resolves_to_the_title(resolver):
    r = resolver.resolve(act("Lorem Code of 2030"))
    assert r.outcome == "CODIFIED" and r.cite == "97 U.S.C. 5(a)"
    assert "title 97" in r.evidence[0]


@pytest.mark.parametrize("name", ["Lorem Code of 2031",      # the notes never use this name
                                  "Ipsum Code of 2030",      # not the title's heading
                                  "Lorem Code"])             # no year: not this rule
def test_only_a_name_the_index_bears_out(resolver, name):
    assert resolver.title_act(name) is None
    assert resolver.resolve(act(name)).outcome != "CODIFIED"


def test_a_section_the_title_lacks_is_not_found(resolver):
    r = resolver.resolve(act("Lorem Code of 2030", section="6", path=()))
    assert r.outcome == "UNKNOWN" and "97 U.S.C. 6" in r.reason
