# Web fixtures

What `tests/test_websearch.py`, `tests/test_pagetext.py` and `tests/test_tools_web.py` read. No
test opens a real connection.

The search pages are **hand-made**, with made-up results (example.org and the like):

* `ddg_*.html` and `mojeek_*.html` from the class names other scrapers use. Neither service
  could be fetched where the tests were written, and both refuse a program that says what it
  is (tried from a home connection in December 2026), so these stand for a day one of them
  answers again.
* `startpage_*.html` after the markup of Startpage's real pages: its home page with the search
  form and its token, a page of results (with the links that lead back to Startpage and the
  one result no visitor sees), "no results", and the page that asks for proof of being a
  person. The real pages a home connection got under Oracle's own name in December 2026 were
  read with the same parser (10 results each); they are not kept here.
* `bing_news.xml`, `searxng.json` and `wikipedia.json` in the shape those services answer in.

To see what the services send today, from a home connection:

    python tools/websearch_probe.py --save some-folder

That saves what each search service answered to one fixed, harmless query (no cookie is sent, so
the pages hold nothing personal). Refresh a fixture from it when a service changes its page.
Keep `ddg_redesigned.html` hand-made: it stands for a page whose class names changed, which
only the fallback rule can read.

The tests read these files as bytes and do not depend on line endings.
