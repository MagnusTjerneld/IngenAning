import random

import pytest
from fastapi.testclient import TestClient

from app.game import CATEGORIES, GameError, Room, laps_for
from app.main import app


def values(view):
    """Alla värden i en vy. Ordet ska jämföras helt, annars träffar "ko" i kategorins id "koket"."""
    if isinstance(view, dict):
        view = list(view.values())
    if isinstance(view, list):
        return [v for item in view for v in values(item)]
    return [view]


def make_room(n=4, seed=1):
    room = Room("TEST", random.Random(seed))
    players = [room.add_player(f"P{i}") for i in range(n)]
    return room, [p.id for p in players]


def test_laps():
    assert [laps_for(n) for n in (3, 5, 6, 9)] == [2, 2, 1, 1]


def test_words_unique_per_category():
    for c in CATEGORIES:
        assert len(c["words"]) == len(set(c["words"])) >= 15, c["id"]


def test_needs_three_players_and_host():
    room, ids = make_room(2)
    with pytest.raises(GameError):
        room.start_round(ids[0])
    room, ids = make_room(3)
    with pytest.raises(GameError):
        room.start_round(ids[1])
    room.start_round(ids[0])
    assert room.phase == "clues"


def test_spy_and_tv_never_get_word_before_reveal():
    room, ids = make_room(5)
    room.start_round(ids[0])
    r = room.round

    def check():
        spy_view = room.view_for(r.spy)
        assert r.word not in values(spy_view)
        assert spy_view["you"]["role"] == "spy"
        assert r.word not in values(room.view_tv())
        for k in r.knowers:
            assert room.view_for(k)["you"]["word"] == r.word

    check()
    assert "spyId" not in room.view_tv()
    room.open_vote(ids[0])
    check()
    assert "spyId" not in room.view_for(r.knowers[0])
    for p in r.participants:
        room.vote(p, next(x for x in r.participants if x != p))
    assert room.phase == "guess"
    check()  # den ovetande är utpekad men ordet är fortfarande hemligt för hen och TV:n
    assert room.view_tv()["spyId"] == r.spy


def play(room, spy_votes=None, jury=()):
    """Spelar en runda. spy_votes = hur många som pekar ut den ovetande (None = alla)."""
    room.start_round(room.host_id)
    r = room.round
    room.open_vote(room.host_id)
    for i, k in enumerate(r.knowers):
        target = r.spy if spy_votes is None or i < spy_votes else next(x for x in r.knowers if x != k)
        room.vote(k, target)
    assert room.phase == "vote"  # väntar på den ovetandes bluffröst
    room.vote(r.spy, r.knowers[0])
    assert room.phase == "guess"
    for k, ok in zip(r.knowers, jury):
        if room.phase == "guess":
            room.jury_vote(k, ok)
    assert room.phase == "reveal"
    return r


def test_majority_yes_scores_and_bluff_vote_is_ignored():
    room, ids = make_room(5)
    r = play(room, jury=[False, True, True, True])
    res = r.result
    assert res["outcome"] == "approved" and (res["juryYes"], res["juryNo"]) == (3, 1)  # klart vid majoritet
    assert res["pointed"] == 4 and res["hid"] is False
    assert sum(t["count"] for t in res["tally"]) == 4  # bluffrösten räknas inte
    assert room.players[r.spy].score == 2
    assert all(room.players[k].score == 1 for k in r.knowers)


def test_jury_tie_is_not_a_majority():
    room, ids = make_room(5)
    r = play(room, jury=[False, True, False, True])
    assert r.result["outcome"] == "rejected" and (r.result["juryYes"], r.result["juryNo"]) == (2, 2)
    assert room.players[r.spy].score == 0


@pytest.mark.parametrize("ok", [True, False])
def test_one_juror_never_decides_even_if_the_others_sleep(ok):
    room, ids = make_room(4)
    room.start_round(ids[0])
    r = room.round
    for p in ids[1:]:
        room.set_connected(p, False)
    room.open_vote(ids[0])
    room.vote(ids[0], "" if ids[0] == r.spy else r.spy)
    assert room.phase == "vote"  # de somnade mobilerna räknas fortfarande
    room.force_close(ids[0])
    for p in ids[1:]:
        room.set_connected(p, True)
    room.jury_vote(r.knowers[0], ok)
    assert room.phase == "guess"
    room.jury_vote(r.knowers[1], ok)  # två av tre är majoritet
    assert r.result["outcome"] == ("approved" if ok else "rejected")


def test_sleeping_host_does_not_keep_the_deciding_vote():
    room, ids = make_room(4)
    room.start_round(ids[0])
    room.round.spy = ids[3]
    room.open_vote(ids[0])
    for p in ids:
        room.vote(p, next(x for x in ids if x != p))
    room.jury_vote(ids[1], True)
    room.jury_vote(ids[2], False)
    room.set_connected(ids[0], False)
    assert room.decider() == ids[1]


def test_jury_rejects_and_hidden_bonus():
    room, ids = make_room(5)
    r = play(room, spy_votes=1, jury=[False, True, False, False])
    assert r.result["outcome"] == "rejected" and (r.result["juryYes"], r.result["juryNo"]) == (1, 3)
    assert r.result["hid"] is True  # 1 av 4 pekade ut hen
    assert room.players[r.spy].score == 1
    assert sum(room.players[k].score for k in r.knowers) == 1


def test_half_pointing_is_not_hidden():
    room, ids = make_room(5)
    r = play(room, spy_votes=2, jury=[False, False, False])
    assert r.result["outcome"] == "rejected" and r.result["hid"] is False
    assert room.players[r.spy].score == 0


def test_spy_bluff_needs_no_target():
    room, ids = make_room(4)
    room.start_round(ids[0])
    r = room.round
    room.open_vote(ids[0])
    room.vote(r.spy, "")
    assert r.spy in room.view_tv()["round"]["locked"]
    with pytest.raises(GameError):
        room.vote(r.knowers[0], "")


def test_host_decides_after_one_minute():
    room, ids = make_room(4)
    clock = [100.0]
    room.now = lambda: clock[0]
    room.start_round(ids[0])
    r = room.round
    r.spy = ids[3]
    room.open_vote(ids[0])
    for p in r.participants:
        room.vote(p, next(x for x in r.participants if x != p))
    assert room.view_tv()["round"]["juryLeft"] == 67300
    room.jury_vote(ids[1], False)
    clock[0] += 55
    with pytest.raises(GameError):
        room.decide(ids[0], True)  # för tidigt
    clock[0] += 15
    assert room.view_tv()["round"]["juryLeft"] == 0
    with pytest.raises(GameError):
        room.decide(r.spy, True)  # den ovetande avgör aldrig själv
    room.decide(ids[0], True)
    assert r.result["outcome"] == "approved" and r.result["decidedBy"] == ids[0]


def test_vote_counts_show_before_the_reveal_without_the_bluff():
    room, ids = make_room(4)
    room.start_round(ids[0])
    r = room.round
    room.open_vote(ids[0])
    a, b, c = r.knowers
    room.vote(a, r.spy)
    room.vote(b, r.spy)
    assert "voteCounts" not in room.view_tv()  # hemligt tills alla har röstat
    room.vote(c, a)
    room.vote(r.spy, "")
    assert room.view_tv()["voteCounts"] == {r.spy: 2, a: 1}
    assert room.view_for(b)["voteCounts"] == {r.spy: 2, a: 1}


def test_only_jurors_decide():
    room, ids = make_room(4)
    room.start_round(ids[0])
    r = room.round
    room.open_vote(ids[0])
    with pytest.raises(GameError):
        room.jury_vote(r.knowers[0], True)  # för tidigt
    for p in r.participants:
        room.vote(p, next(x for x in r.participants if x != p))
    with pytest.raises(GameError):
        room.jury_vote(r.spy, True)  # den ovetande dömer inte sig själv
    room.jury_vote(r.knowers[0], False)
    with pytest.raises(GameError):
        room.jury_vote(r.knowers[0], True)


def test_disconnect_does_not_block_and_force_works():
    room, ids = make_room(4)
    room.start_round(ids[0])
    r = room.round
    room.open_vote(ids[0])
    slow = next(p for p in r.participants if p != ids[0])
    for p in r.participants:
        if p != slow:
            room.vote(p, next(x for x in r.participants if x != p))
    assert room.phase == "vote"
    room.set_connected(slow, False)
    assert room.phase == "vote"  # värden får själv välja att gå vidare
    room.force_close(ids[0])
    assert room.phase == "guess"
    for k in r.knowers:
        if k != slow and room.phase == "guess":
            room.jury_vote(k, False)
    assert room.phase == "reveal"  # den frånkopplade jurymedlemmen blockerar inte

    room.set_connected(slow, True)
    room.start_round(ids[0])
    room.open_vote(ids[0])
    for p in ids:
        if p != slow:
            room.vote(p, next(x for x in ids if x != p))
    room.set_connected(slow, False)
    room.force_close(ids[0])
    assert room.phase == "guess"
    with pytest.raises(GameError):
        room.force_close(ids[0])  # juryn avgörs av röster eller av den som dömer, inte genom att hoppa över


def test_words_do_not_repeat_until_exhausted():
    room, ids = make_room(3)
    room.set_category(ids[0], "bondgard")
    seen = []
    for _ in range(16):
        room.start_round(ids[0])
        seen.append(room.round.word)
        room.open_vote(ids[0])
        for p in ids:
            room.vote(p, next(x for x in ids if x != p))
        for k in room.round.knowers:
            room.jury_vote(k, True)
    assert len(set(seen)) == 16


def test_full_round_over_websocket():
    client = TestClient(app)
    with client.websocket_connect("/ws") as host:
        host.send_json({"t": "create", "name": "Värd"})
        joined = host.receive_json()
        code, host_id = joined["code"], joined["pid"]
        host.receive_json()
        with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b, \
                client.websocket_connect("/ws") as tv:
            socks = {host_id: host}
            for s, name in ((a, "Elsa"), (b, "Nils")):
                s.send_json({"t": "join", "code": code.lower(), "name": name})
                socks[s.receive_json()["pid"]] = s
            tv.send_json({"t": "tv", "code": code})
            assert tv.receive_json()["pid"] is None

            def drain(sock, phase):
                while True:
                    m = sock.receive_json()
                    if m["t"] == "state" and m["state"]["phase"] == phase:
                        return m["state"]

            a.send_json({"t": "start"})  # inte värd
            while True:
                m = a.receive_json()
                if m["t"] == "error":
                    break
            host.send_json({"t": "start"})
            views = {pid: drain(s, "clues") for pid, s in socks.items()}
            tv_view = drain(tv, "clues")
            spies = [pid for pid, v in views.items() if v["you"]["role"] == "spy"]
            assert len(spies) == 1
            spy = spies[0]
            word = next(v["you"]["word"] for pid, v in views.items() if pid != spy)
            assert "word" not in views[spy]["you"] and word not in values(tv_view)

            host.send_json({"t": "openVote"})
            for pid, s in socks.items():
                drain(s, "vote")
                s.send_json({"t": "vote", "target": spy if pid != spy else host_id if spy != host_id else next(p for p in socks if p != spy)})
            for pid, s in socks.items():
                st = drain(s, "guess")
                assert st["spyId"] == spy
                if pid != spy:
                    s.send_json({"t": "jury", "ok": False})
                else:
                    assert word not in values(st)
            assert word not in values(drain(tv, "guess"))
            final = drain(host, "reveal")
            assert final["result"]["outcome"] == "rejected"
            assert final["result"]["spyId"] == spy
            scores = {p["id"]: p["score"] for p in final["players"]}
            assert scores[spy] == 0 and sum(scores.values()) == 2
            assert drain(tv, "reveal")["result"]["word"] == word


def test_rejoin_by_name_takes_the_same_seat_mid_round():
    client = TestClient(app)
    with client.websocket_connect("/ws") as host:
        host.send_json({"t": "create", "name": "Värd"})
        code = host.receive_json()["code"]
        with client.websocket_connect("/ws") as a:
            a.send_json({"t": "join", "code": code, "name": "Elsa"})
            a.receive_json()
            with client.websocket_connect("/ws") as b:
                b.send_json({"t": "join", "code": code, "name": "Nils"})
                nils = b.receive_json()["pid"]
                # samma namn medan Nils är ansluten: avvisas
                with client.websocket_connect("/ws") as dup:
                    dup.send_json({"t": "join", "code": code, "name": " nils "})
                    err = dup.receive_json()
                    assert err["t"] == "error" and err["fatal"]
                host.send_json({"t": "start"})
            # Nils tappar anslutningen mitt i rundan och kommer tillbaka från en annan webbläsare, utan sitt id
            with client.websocket_connect("/ws") as b2:
                b2.send_json({"t": "join", "code": code, "name": "nils"})
                again = b2.receive_json()
                assert again["t"] == "joined" and again["pid"] == nils
                state = b2.receive_json()["state"]
                assert state["phase"] == "clues" and state["you"]["inRound"] is True
                assert len(state["players"]) == 3


def test_ping_gets_pong():
    client = TestClient(app)
    with client.websocket_connect("/ws") as s:
        s.send_json({"t": "ping"})
        assert s.receive_json() == {"t": "pong"}
