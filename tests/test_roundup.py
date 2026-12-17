from datetime import datetime
from zoneinfo import ZoneInfo

from roundup import proof, verify
from roundup.cli import main
from roundup.mailchimp import Mailchimp
from roundup.match import match_events, name_similarity
from roundup.models import Event, RoundupItem

TZ = ZoneInfo("America/Chicago")


def ev(source, name, h, m=0, day=9, loc="", reg="", sid="x", desc=""):
    return Event(source=source, source_id=sid, name=name, location=loc, registration_url=reg,
                 starts_at=datetime(2027, 1, day, h, m, tzinfo=TZ), description=desc)


def test_name_similarity():
    assert name_similarity("Men's Breakfast", "Mens Breakfast") == 1.0
    assert name_similarity("Women's Bible Study Kickoff", "Women's Bible Study Kick-off") == 1.0
    assert name_similarity("Men's Breakfast", "Choir Rehearsal") < 0.6
    assert name_similarity("Mens Bfast", "Men's Breakfast", {"Mens Bfast": "Men's Breakfast"}) == 1.0


def test_matching_prefers_signup_id_in_url():
    p = ev("pco_calendar", "Breakfast", 8, reg="https://x.churchcenter.com/registrations/events/101")
    s1 = ev("registrations", "Breakfast", 8, sid="555:t1")
    s2 = ev("registrations", "Totally different name", 8, sid="101:t2")
    items, _, left = match_events([p], [], [s1, s2])
    assert items[0].signup is s2 and left == [s1]


def test_time_and_location_mismatch():
    item = RoundupItem(primary=ev("pco_calendar", "Study", 19, loc="Room 201"),
                       google=ev("google_calendar", "Study", 19, 30, loc="Room 201"),
                       signup=ev("registrations", "Study", 19, loc="Room 204", sid="1:1"))
    item.signup.registration_url = "https://a/1"
    checks = {i.check for i in verify.check_item(item, {})}
    assert "google_time_mismatch" in checks
    assert "signup_location_mismatch" in checks
    assert "signup_time_mismatch" not in checks


def test_facts_in_description():
    item = RoundupItem(primary=ev("pco_calendar", "Lunch", 12, 15, day=3))  # Sunday Jan 3
    msgs = proof.check_facts_in_text("Join us Saturday, January 4 at 12:30 PM. Every Monday too.",
                                     "Description", item)
    checks = sorted(i.check for i in msgs)
    assert checks == ["date_mismatch", "time_mention_mismatch", "weekday_mismatch"]


def test_spelling_ignores_proper_nouns():
    from roundup.proof import _spellchecker
    sc = _spellchecker(None)
    found = proof.check_text("Pastor Zeke hosts a delicous lunch at Wildwood", "d", "e", sc)
    assert [i.message for i in found if i.check == "spelling"][0].startswith("Possible misspelling \u201cdelicous")
    assert len([i for i in found if i.check == "spelling"]) == 1


def test_sample_run_end_to_end(tmp_path):
    code = main(["--sample", "--dry-run"])
    assert code == 1  # sample data contains deliberate errors


def test_mailchimp_request_shape():
    calls = []

    class FakeResp:
        def __init__(self, data):
            self.status_code, self._d, self.content = 200, data, b"1"

        def json(self):
            return self._d

    class FakeSession:
        auth = None

        def request(self, method, url, timeout=None, json=None):
            calls.append((method, url, json))
            if url.endswith("/campaigns"):
                return FakeResp({"id": "c1", "web_id": 9})
            if url.endswith("send-checklist"):
                return FakeResp({"is_ready": True, "items": []})
            return FakeResp({})

    mc = Mailchimp("abc-us21", session=FakeSession())
    out = mc.create_draft(list_id="L", subject="S", preview_text="P", title="T", from_name="F",
                          reply_to="r@x.org", html="<p>h</p>", plain="h")
    assert calls[0][1] == "https://us21.api.mailchimp.com/3.0/campaigns"
    assert calls[0][2]["type"] == "regular" and calls[0][2]["settings"]["subject_line"] == "S"
    assert calls[1][0] == "PUT" and calls[1][1].endswith("/campaigns/c1/content")
    assert not any("/actions/send" in c[1] for c in calls)  # never sends
    assert out["checklist"]["is_ready"] is True


def test_settings_mask_roundtrip(tmp_path, monkeypatch):
    from roundup import settings as st
    monkeypatch.setattr(st, "app_dir", lambda: tmp_path)
    st.save({"secrets": {"MAILCHIMP_API_KEY": "abcdef123456-us21"}, "config": {"church_name": "X"}})
    shown = st.masked(st.load())
    assert shown["secrets"]["MAILCHIMP_API_KEY"].startswith(st.MASK)
    st.save({"secrets": {"MAILCHIMP_API_KEY": shown["secrets"]["MAILCHIMP_API_KEY"]}})  # unchanged
    assert st.load()["secrets"]["MAILCHIMP_API_KEY"] == "abcdef123456-us21"
    assert st.load()["config"]["church_name"] == "X"
    assert st.load()["config"]["copy"]["register_button"] == "Register"  # defaults kept


def test_custom_date_ranges():
    import pytest
    from roundup.pipeline import window_for
    from roundup.render import range_label
    cfg = {"window_start_weekday": 6, "days_ahead": 7}
    s, e = window_for(cfg, TZ, "2027-01-05", "2027-01-31")
    assert (s.day, e.day, (e - s).days) == (5, 1, 27)  # end is exclusive: midnight Feb 1
    s, e = window_for(cfg, TZ, "2027-01-05", None)
    assert (e - s).days == 7
    s, e = window_for(cfg, TZ, "2027-01-05", "2027-01-05")
    assert (e - s).days == 1
    with pytest.raises(ValueError, match="before the start"):
        window_for(cfg, TZ, "2027-01-09", "2027-01-03")
    with pytest.raises(ValueError, match="valid date"):
        window_for(cfg, TZ, "2027-02-30", None)
    with pytest.raises(ValueError, match="366"):
        window_for(cfg, TZ, "2027-01-01", "2028-06-01")
    d = lambda m, dd, y=2027: datetime(y, m, dd, tzinfo=TZ)
    assert range_label(d(1, 3), d(1, 17)) == "January 3\u201317"
    assert range_label(d(1, 28), d(2, 14)) == "January 28 \u2013 February 14"
    assert range_label(d(12, 28, 2026), d(1, 3)) == "December 28, 2026 \u2013 January 3, 2027"
    assert range_label(d(1, 9), d(1, 9)) == "Saturday, January 9"


def test_custom_range_heading_and_unknown_placeholder():
    from roundup.render import render
    cfg = {"church_name": "Grace", "window_start_weekday": 6, "days_ahead": 7,
           "copy": {"subject": "{church} events {dates} {oops}", "intro": "Coming up {dates}."}}
    item = RoundupItem(primary=ev("pco_calendar", "Breakfast", 8, day=9))
    r = render([item], cfg, datetime(2027, 1, 5, tzinfo=TZ), datetime(2027, 1, 20, 23, 59, tzinfo=TZ))
    assert r.subject == "Grace events January 5\u201320 {oops}"
    assert "Coming up: January 5\u201320" in r.plain and "Coming up January 5\u201320." in r.plain
    week = render([item], cfg, datetime(2027, 1, 3, tzinfo=TZ), datetime(2027, 1, 9, 23, 59, 59, tzinfo=TZ))
    assert "Coming up: week of January 3" in week.plain


def test_suggestions_on_sample():
    from roundup.pipeline import default_config, gather
    g = gather(default_config(), {}, sample=True)
    by = {c.item.primary.name: c for c in g.candidates}
    assert by["Men's Breakfast"].suggested and by["Men's Breakfast"].origin == "pco"
    assert ("+", "Featured in PCO Calendar") in by["Men's Breakfast"].reasons
    assert not by["Sunday Worship"].suggested            # weekly routine
    assert not by["Choir Rehearsal"].suggested           # internal + Google only
    assert not by["Winter Youth Retreat"].suggested      # full
    assert by["Baptism Class"].origin == "signup" and by["Baptism Class"].suggested


def test_history_overrides_rules():
    from roundup.pipeline import default_config, gather
    g = gather(default_config(), {}, sample=True,
               history={"sunday worship": "include", "mens breakfast": "exclude"})
    by = {c.item.primary.name: c for c in g.candidates}
    assert by["Sunday Worship"].suggested
    assert not by["Men's Breakfast"].suggested


def test_run_with_selection(tmp_path):
    from roundup import suggest
    from roundup.pipeline import default_config, gather, run
    cfg = default_config()
    g = gather(cfg, {}, sample=True)
    keys = [c.key for c in g.candidates if c.item.primary.name in ("Baptism Class", "Sunday Worship")]
    res = run(cfg, {}, out_root=tmp_path, sample=True, dry_run=True, selected=keys)
    assert sorted(i.primary.name for i in res.items) == ["Baptism Class", "Sunday Worship"]
    assert "Baptism Class" in res.rendered.plain and "Men's Breakfast" not in res.rendered.plain
    assert "/registrations/events/105" in res.rendered.plain   # signup-only event keeps its link
    assert "Not included" in (res.out_dir / "report.html").read_text(encoding="utf-8")
    mem = suggest.remember({}, res.candidates, set(keys))
    assert mem["baptism class"] == "include" and mem["mens breakfast"] == "exclude"
    # default behaviour unchanged: every PCO Calendar event
    res2 = run(cfg, {}, out_root=tmp_path / "b", sample=True, dry_run=True)
    assert len(res2.items) == 5
    res3 = run(cfg, {}, out_root=tmp_path / "c", sample=True, dry_run=True, use_suggestions=True)
    assert {i.primary.name for i in res3.items} == {c.item.primary.name for c in g.candidates if c.suggested}


def test_brand_artwork_upload_is_cached():
    from roundup import brand
    uploads = []

    class FakeMC:
        base = "https://us21.api.mailchimp.com/3.0"

        def upload_file(self, name, data):
            uploads.append(name)
            return {"full_size_url": f"https://mcusercontent.com/{name}"}

    urls, cache = brand.mailchimp_assets(FakeMC(), {})
    assert set(urls) == set(brand.FILES) and len(uploads) == 4
    urls2, cache2 = brand.mailchimp_assets(FakeMC(), cache)
    assert urls2 == urls and len(uploads) == 4   # nothing uploaded the second time


def test_email_uses_brand_and_falls_back_to_text():
    from roundup.pipeline import default_config
    from roundup.render import render
    cfg = default_config()
    item = RoundupItem(primary=ev("pco_calendar", "Breakfast", 8, day=9, reg="https://x/1"))
    s, e = datetime(2027, 1, 3, tzinfo=TZ), datetime(2027, 1, 9, 23, 59, 59, tzinfo=TZ)
    with_art = render([item], cfg, s, e, assets={"icon": "I.png", "wordmark": "W.png", "grid": "G.png",
                                                  "footer_wordmark": "F.png"})
    assert "#2d35a2" in with_art.html and "W.png" in with_art.html and "Big Caslon" in with_art.html
    no_art = render([item], cfg, s, e, assets=None)
    assert "W.png" not in no_art.html and "Evanston Vineyard" in no_art.html


class _FakePCO:
    """Answers Planning Center requests from a list of pages; records the params used."""
    def __init__(self, pages_by_mode, fail_ranged=None):
        self.pages, self.fail_ranged, self.calls, self.auth, self.headers = pages_by_mode, fail_ranged, [], None, {}

    def get(self, url, params=None, timeout=None):
        import requests
        mode = "ranged" if params and "where[starts_at][lt]" in params else ("next" if params is None else "future")
        self.calls.append(mode)
        if mode == "ranged" and self.fail_ranged:
            r = requests.Response(); r.status_code = self.fail_ranged; r.url = url
            return _Resp(r, raise_=True)
        key = self._key if mode == "next" else mode
        self._key = key
        page_list = self.pages.get(key, [])
        i = getattr(self, "_i", 0) if mode == "next" else 0
        self._i = i + 1
        doc = page_list[i] if i < len(page_list) else {"data": []}
        return _Resp(doc)


class _Resp:
    def __init__(self, doc, raise_=False):
        self.doc, self.raise_, self.status_code, self.headers = doc, raise_, 200, {}

    def raise_for_status(self):
        import requests
        if self.raise_:
            raise requests.HTTPError(response=self.doc)

    def json(self):
        return self.doc


def _inst(iid, starts, ends, name="Ev", **attrs):
    a = {"starts_at": starts, "ends_at": ends, "location": "", "church_center_url": ""}
    a.update(attrs)
    return {"type": "EventInstance", "id": iid, "attributes": a,
            "relationships": {"event": {"data": {"type": "Event", "id": "e" + iid}}}}


def _page(insts, more=False, **event_attrs):
    inc = [{"type": "Event", "id": "e" + i["id"], "attributes": {"name": "Event " + i["id"], **event_attrs}}
           for i in insts]
    return {"data": insts, "included": inc, "links": {"next": "https://next" if more else None}}


def _fetch(session):
    from roundup.sources import pco
    client = pco.PCOClient("a", "b", session=session)
    s, e = datetime(2027, 1, 3, tzinfo=TZ), datetime(2027, 1, 10, tzinfo=TZ)
    return pco.fetch_calendar(client, s, e, TZ, {})


def test_pco_keeps_events_after_an_out_of_order_item():
    pages = {"ranged": [_page([
        _inst("1", "2027-01-04T18:00:00Z", "2027-01-04T19:00:00Z"),
        _inst("2", "2027-01-20T18:00:00Z", "2027-01-20T19:00:00Z"),   # beyond the window
        _inst("3", "2027-01-06T18:00:00Z", "2027-01-06T19:00:00Z"),   # in window, after it
    ])]}
    assert [e.source_id for e in _fetch(_FakePCO(pages))] == ["1", "3"]


def test_pco_keeps_events_already_under_way():
    pages = {"ranged": [_page([_inst("1", "2027-01-01T23:00:00Z", "2027-01-04T18:00:00Z")])]}
    assert [e.source_id for e in _fetch(_FakePCO(pages))] == ["1"]


def test_pco_falls_back_when_range_query_refused_or_ignored():
    future = {"future": [_page([_inst("9", "2027-01-05T18:00:00Z", "2027-01-05T19:00:00Z")])]}
    s = _FakePCO(future, fail_ranged=400)
    assert [e.source_id for e in _fetch(s)] == ["9"] and s.calls[:2] == ["ranged", "future"]
    ignored = dict(future, ranged=[_page([_inst("1", "2019-01-01T18:00:00Z", "2019-01-01T19:00:00Z")], more=True)])
    s2 = _FakePCO(ignored)
    assert [e.source_id for e in _fetch(s2)] == ["9"] and "future" in s2.calls
    empty = dict(future, ranged=[{"data": [], "included": [], "links": {}}])
    assert [e.source_id for e in _fetch(_FakePCO(empty))] == ["9"]


def test_pco_flags_instead_of_dropping():
    pages = {"ranged": [
        _page([_inst("1", "2027-01-04T18:00:00Z", "2027-01-04T19:00:00Z")], visible_in_church_center=False),
    ]}
    evs = _fetch(_FakePCO(pages))
    assert len(evs) == 1 and evs[0].skip_reason == "Hidden from Church Center"
    pages = {"ranged": [_page([_inst("1", "2027-01-04T18:00:00Z", "2027-01-04T19:00:00Z", canceled=True)])]}
    assert _fetch(_FakePCO(pages))[0].skip_reason == "Canceled in PCO Calendar"


def test_sample_lists_hidden_pending_canceled_unticked():
    from roundup.pipeline import default_config, gather
    g = gather(default_config(), {}, sample=True)
    by = {c.item.primary.name: c for c in g.candidates}
    for name in ("Prayer Night", "Worship Night", "Finance Class"):
        assert name in by and not by[name].suggested
    g2 = gather(default_config(), {}, sample=True, history={"finance class": "include", "prayer night": "include"})
    by2 = {c.item.primary.name: c for c in g2.candidates}
    assert not by2["Finance Class"].suggested      # canceled is never pre-ticked
    assert by2["Prayer Night"].suggested           # you included it before, so it's ticked again
