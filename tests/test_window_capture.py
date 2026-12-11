from blockpuzzle_bot.window_capture import _title_match_rank


def test_window_title_matching_prefers_exact_and_prefix_matches() -> None:
    assert _title_match_rank("Roblox", "Roblox") == 3
    assert _title_match_rank("Roblox - Classic", "Roblox") == 2
    assert _title_match_rank("Roblox | Local fixture", "Roblox") == 2
    assert _title_match_rank("My BlockPuzzleBotRoblox notes", "Roblox") == 1
    assert _title_match_rank("Unrelated window", "Roblox") == 0
    assert _title_match_rank("Roblox", "") == 0
