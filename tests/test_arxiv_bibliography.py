from arxiv.arxiv_bibliography import arxiv_query_builder, transform_xml


def test_arxiv_query_builder_contains_ads_and_arxiv_links() -> None:
    query = arxiv_query_builder("Crab Pulsar")

    assert "adsabs.harvard.edu" in query.ads
    assert "arxiv.org" in query.arxiv_url
    assert "export.arxiv.org/api/query" in query.arxiv_api


def test_transform_xml_returns_expected_entry() -> None:
    xml = """\
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <published>2026-12-18T10:00:00Z</published>
        <title>Periodic timing variability</title>
        <summary>Time series folding and period analysis.</summary>
        <author><name>Jane Doe</name></author>
        <link rel="alternate" href="https://example.org/article"/>
      </entry>
    </feed>
    """

    rows = transform_xml(xml)

    assert len(rows) == 1
    assert rows[0]["title"] == "Periodic timing variability"
    assert rows[0]["authors"] == "Jane Doe"
    assert rows[0]["url"] == "https://example.org/article"
