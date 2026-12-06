import pytest
from lichess_study_creator.pgn import one_game, parse_games, differences

PGN = '[Event "Test"]\n[White "Alice"]\n[Black "Bob"]\n[Date "2026.01.01"]\n[Result "*"]\n\n1. e4 {hello} e5 (1... c5 $1 {Sicilian}) 2. Nf3 *'


def test_comments_variations_nags_roundtrip():
    game = one_game(PGN)
    assert not differences(game, one_game(game.export()))
    assert "Sicilian" in game.export()


@pytest.mark.parametrize("pgn", ["1. e4 garbage e5 *", "1. e4 e5 {unclosed", "1. e4 (1. d4 *", "1. e4 e5 2. Bh6 *", "1. e4 e5", "1. e4 e5 * 2. Nf3", '[Result "1-0"]\n\n1. e4 0-1', "1. e4 ) e5 *", "1. e4 -- *"])
def test_malformed_is_never_silently_accepted(pgn):
    assert any(g.error for g in parse_games(pgn))


def test_two_games_stay_separate():
    games = parse_games(PGN + "\n\n" + PGN)
    assert len(games) == 2
    assert all(not g.error for g in games)
    assert games[0].fingerprint == games[1].fingerprint


def test_fen_start_and_verification():
    pgn = '[SetUp "1"]\n[FEN "8/8/8/8/8/5k2/7P/7K w - - 0 1"]\n[Result "*"]\n\n1. h4 *'
    source = one_game(pgn)
    assert not differences(source, one_game(source.export()))
    assert differences(one_game(PGN), one_game(PGN.replace("hello", "changed")))


def test_duplicate_identity_ignores_annotations_but_verification_does_not():
    a, b = one_game(PGN), one_game(PGN.replace("hello", "different"))
    assert a.fingerprint == b.fingerprint
    assert differences(a, b)


def test_invalid_game_does_not_hide_next_game():
    games = parse_games('1. e4 garbage *\n\n' + PGN)
    assert len(games) == 2 and games[0].error and not games[1].error
