"""Deterministic instant-skill tests (no LLM, fixed clock: Sat 19 Dec 2026 15:00)."""

from __future__ import annotations

from datetime import datetime


def _ts(*args) -> float:
    return datetime(*args).timestamp()


# ---------------------------------------------------------------------------
# Conversation
# ---------------------------------------------------------------------------
def test_conversation_skills(ask, env):
    assert "F.R.I.D.A.Y." in ask("who are you").speech
    help_result = ask("help")
    assert help_result.intent == "help"
    assert "reminders" in help_result.speech and "quick maths" in help_result.speech.lower()
    assert "offline" in help_result.speech

    greeting = ask("hello")
    assert greeting.intent == "greeting" and greeting.speech.startswith("Afternoon, boss.")
    assert ask("thanks").speech == "Any time, boss."
    assert ask("cheerio").speech == "I'll be here, boss. Mind yourself."
    assert ask("how's the craic").intent == "smalltalk"
    assert "Grand altogether" in ask("what's the craic").speech
    assert ask("never mind").speech == "No bother."
    assert ask("forget it").speech == "No bother."

    env.db.add_message("user", "old message")
    cleared = ask("clear the chat")
    assert cleared.intent == "clear_chat" and cleared.action == "clear_history"
    assert env.db.recent_messages(10) == []


# ---------------------------------------------------------------------------
# Time & date
# ---------------------------------------------------------------------------
def test_time_and_date(ask):
    assert ask("what time is it").speech == "It's 3:00 PM."
    assert ask("what's the time?").speech == "It's 3:00 PM."
    assert ask("Friday, what's the date?").speech == "It's Saturday, 19 December 2026."
    assert ask("what day is it").speech == "It's Saturday, 19 December 2026."
    both = ask("what's the time and date")
    assert both.intent == "time_date" and both.speech == "It's 3:00 PM on Saturday, 19 December 2026."
    assert ask("what time is it in Tokyo") is None


# ---------------------------------------------------------------------------
# Reminders
# ---------------------------------------------------------------------------
def test_reminder_absolute_clock_time(ask, env):
    r = ask("remind me to call mam at 6pm")
    assert r.intent == "reminder_set"
    assert r.speech == "Right, I'll remind you to call mam at 6:00 PM."
    rem = r.data["reminder"]
    assert rem["text"] == "call mam"
    assert rem["due_ts"] == _ts(2026, 12, 19, 18, 0)
    assert rem["due_label"] == "at 6:00 PM"


def test_reminder_relative_duration(ask, env):
    r = ask("remind me in 10 minutes to check the oven")
    assert r.intent == "reminder_set"
    assert r.speech == (
        "Right, I'll remind you to check the oven at 3:10 PM. That's in 10 minutes."
    )
    assert r.data["reminder"]["due_ts"] == _ts(2026, 12, 19, 15, 10)
    assert r.data["reminder"]["text"] == "check the oven"

    half = ask("remind me in half an hour to stretch")
    assert half.data["reminder"]["due_ts"] == _ts(2026, 12, 19, 15, 30)
    assert half.data["reminder"]["text"] == "stretch"
    assert "That's in 30 minutes." in half.speech

    hour_half = ask("remind me in an hour and a half to turn off the soup")
    assert hour_half.data["reminder"]["due_ts"] == _ts(2026, 12, 19, 16, 30)
    assert hour_half.data["reminder"]["text"] == "turn off the soup"

    compound = ask("remind me in 1 hour 30 minutes to call the garage")
    assert compound.data["reminder"]["due_ts"] == _ts(2026, 12, 19, 16, 30)
    assert compound.data["reminder"]["text"] == "call the garage"


def test_reminder_tomorrow_and_about_preposition(ask):
    r = ask("set a reminder for tomorrow at 9:30 am to send the report")
    assert r.intent == "reminder_set"
    assert r.data["reminder"]["text"] == "send the report"
    assert r.data["reminder"]["due_ts"] == _ts(2026, 12, 20, 9, 30)
    assert r.data["reminder"]["due_label"] == "tomorrow at 9:30 AM"
    assert r.speech == "Right, I'll remind you to send the report tomorrow at 9:30 AM."

    about = ask("remind me about the dentist tomorrow at 3:30 pm")
    assert about.data["reminder"]["text"] == "the dentist"
    assert about.data["reminder"]["due_ts"] == _ts(2026, 12, 20, 15, 30)
    assert about.speech == "Right, I'll remind you about the dentist tomorrow at 3:30 PM."


def test_reminder_evening_and_rollover(ask):
    tonight = ask("remind me tonight at 8 to buy milk")
    assert tonight.intent == "reminder_set"
    assert tonight.data["reminder"]["text"] == "buy milk"
    assert tonight.data["reminder"]["due_ts"] == _ts(2026, 12, 19, 20, 0)
    assert tonight.speech == "Right, I'll remind you to buy milk at 8:00 PM."

    # 2pm has already passed at 3pm, so it rolls over to tomorrow.
    rollover = ask("remind me to boil eggs at 2pm")
    assert rollover.data["reminder"]["due_ts"] == _ts(2026, 12, 20, 14, 0)
    assert rollover.speech == "Right, I'll remind you to boil eggs tomorrow at 2:00 PM."

    # "today at 5" said at 3pm means 5pm today.
    later_today = ask("remind me today at 5 to water the plants")
    assert later_today.data["reminder"]["due_ts"] == _ts(2026, 12, 19, 17, 0)
    assert later_today.data["reminder"]["text"] == "water the plants"

    # Past explicit am/pm time rolls to tomorrow.
    past_am = ask("remind me to ring the bank at 11am")
    assert past_am.data["reminder"]["due_ts"] == _ts(2026, 12, 20, 11, 0)


def test_reminder_days_ahead_label(ask):
    r = ask("remind me in 2 days to renew the passport")
    assert r.data["reminder"]["due_ts"] == _ts(2026, 12, 21, 15, 0)
    assert r.data["reminder"]["due_label"] == "on 21 December at 3:00 PM"
    assert r.data["reminder"]["text"] == "renew the passport"


def test_reminder_missing_parts(ask, env):
    missing_time = ask("remind me to call mam")
    assert missing_time.intent == "reminder_missing_time"
    assert "When should I remind you" in missing_time.speech

    missing_task = ask("remind me at 6pm")
    assert missing_task.intent == "reminder_missing_task"
    assert missing_task.speech == "Remind you to do what, boss?"

    bare = ask("remind me")
    assert bare.intent == "reminder_missing"
    assert env.db.list_reminders() == []


def test_reminder_past_tonight_errors(ask, env):
    env.ctx.now_fn = lambda: datetime(2026, 12, 19, 21, 30)
    r = ask("remind me tonight at 8 to buy milk")
    assert r.intent == "reminder_past"
    assert "already passed" in r.speech
    assert env.db.list_reminders() == []


def test_reminders_list_cancel_and_clear(ask, env):
    ask("remind me to call mam at 6pm")
    ask("remind me in 10 minutes to check the oven")
    listed = ask("list reminders")
    assert listed.intent == "reminders_list"
    assert listed.speech.startswith("You've 2 reminders: ")
    assert "1. check the oven, at 3:10 PM" in listed.speech
    assert "2. call mam, at 6:00 PM" in listed.speech

    cancelled = ask("cancel reminder about call mam")
    assert cancelled.intent == "reminders_cancel"
    assert cancelled.speech == "Cancelled the reminder to call mam, boss."
    assert [r["text"] for r in env.db.list_reminders()] == ["check the oven"]

    assert ask("cancel reminder about the dentist").speech == (
        "I couldn't find a pending reminder matching that, boss."
    )
    cleared = ask("clear all reminders")
    assert cleared.intent == "reminders_clear"
    assert cleared.speech == "Cancelled 1 reminder, boss."
    assert ask("list reminders").speech == "No reminders pending, boss."


# ---------------------------------------------------------------------------
# Notes
# ---------------------------------------------------------------------------
def test_notes_flow(ask, env):
    r = ask("take a note: Buy milk")
    assert r.intent == "note_add" and r.speech == "Noted, boss: Buy milk."

    r = ask("remember to ring the plumber")
    assert r.intent == "note_add" and r.speech == "Noted, boss: ring the plumber."

    r = ask("make a note to call the bank")
    assert r.intent == "note_add" and r.data["note"]["content"] == "call the bank"

    listed = ask("show my notes")
    assert listed.intent == "notes_list"
    assert listed.speech == (
        "You've 3 notes. Note 3: call the bank. Note 2: ring the plumber. Note 1: Buy milk."
    )
    assert env.db.list_memories() == []  # "remember to ..." is a note, not a long-term memory

    done = ask("mark note 1 done")
    assert done.speech == "Note 1 marked as done, boss."
    assert ask("mark note 99 done").speech == "I don't have a note numbered 99, boss."

    deleted = ask("delete note 2")
    assert deleted.speech == "Deleted note 2, boss."
    assert [n["id"] for n in env.db.list_notes(include_done=False)] == [3]
    assert len(env.db.list_notes(include_done=True)) == 2

    cleared = ask("clear notes")
    assert cleared.intent == "notes_clear" and cleared.speech == "Cleared 2 notes, boss."
    assert ask("show my notes").speech == "Your notes list is empty, boss."
    assert ask("clear notes").speech == "Your notes were already empty, boss."


# ---------------------------------------------------------------------------
# Memory
# ---------------------------------------------------------------------------
def test_memory_flow(ask, env):
    r = ask("remember that I like tea")
    assert r.intent == "memory_add" and r.speech == "Got it, boss. I'll remember that."
    assert env.db.list_memories()[0]["content"] == "I like tea"

    dup = ask("remember that I like tea")
    assert dup.speech == "I've already got that one, boss."

    ask("remember my sister is called Aoife")
    ask("please remember that my favourite colour is blue")

    about = ask("what do you remember about my sister")
    assert about.intent == "memory_recall"
    assert about.speech == "Here's what I remember about my sister: my sister is called Aoife."

    everything = ask("what do you remember")
    assert everything.intent == "memory_recall"
    assert everything.speech == (
        "Here's what I've got: I like tea; my sister is called Aoife; "
        "my favourite colour is blue."
    )
    assert ask("what do you remember about the stock market").speech == (
        "I don't have anything on the stock market, boss."
    )
    missing = ask("remember")
    assert missing.intent == "memory_missing" and missing.speech == "Remember what, boss?"
    for fragment in ("remember what", "remember that", "remember when?"):
        assert ask(fragment).intent == "memory_missing"
    assert len(env.db.list_memories()) == 3

    forgotten = ask("forget about my sister")
    assert forgotten.intent == "memory_forget"
    assert forgotten.speech == "Forgotten, boss: my sister is called Aoife."
    assert [m["content"] for m in env.db.list_memories()] == [
        "my favourite colour is blue", "I like tea",
    ]
    assert ask("forget about the stock market").speech == "I didn't have anything matching that, boss."

    wiped = ask("forget everything")
    assert wiped.intent == "memory_forget" and wiped.speech == "Memory wiped, boss."
    assert ask("what do you remember").speech == (
        "Nothing saved yet, boss. Say 'remember that...' and I'll hold onto it."
    )


# ---------------------------------------------------------------------------
# System vitals
# ---------------------------------------------------------------------------
def test_system_vitals_skills(ask):
    cpu = ask("cpu usage")
    assert cpu.intent == "cpu" and "percent" in cpu.speech
    ram = ask("how much ram do i have")
    assert ram.intent == "memory" and "gigabytes in use" in ram.speech
    battery = ask("battery")
    assert battery.intent == "battery"
    assert ("Battery's at" in battery.speech) or ("No battery" in battery.speech)
    status = ask("system status")
    assert status.intent == "system_status"
    assert status.speech.startswith("Right now: CPU's at ")
    assert "memory at" in status.speech
    disk = ask("disk space")
    assert disk.intent == "disk" and "gigabytes free" in disk.speech


# ---------------------------------------------------------------------------
# Apps / media / lock / screenshot
# ---------------------------------------------------------------------------
def test_open_whitelisted_apps(ask, env):
    r = ask("open notepad")
    assert r.intent == "app_open" and r.speech == "Opening Notepad." and r.data["app"] == "notepad"
    r = ask("could you launch chrome for me please")
    assert r.speech == "Opening Chrome." and r.data["app"] == "chrome"
    r = ask("Friday, fire up the calculator")
    assert r.data["app"] == "calculator"
    r = ask("open spotify")
    assert r.data["app"] == "spotify" and r.speech == "Opening Spotify."
    assert env.calls["app"] == ["notepad", "chrome", "calculator", "spotify"]

    # Unknown apps are not executed; the message falls through to the LLM.
    env.calls["app"].clear()
    assert ask("open the pod bay doors") is None
    assert env.calls["app"] == []

    # Launcher failure is reported gracefully.
    env.app_error["msg"] = "I couldn't find Chrome, boss — it doesn't seem to be installed."
    r = ask("open chrome")
    assert r.intent == "app_open" and r.data["ok"] is False
    assert r.speech == "I couldn't find Chrome, boss — it doesn't seem to be installed."


def test_media_keys(ask, env):
    assert ask("turn it up").speech == "Turning it up."
    assert ask("could you turn the volume down a bit please").speech == "Turning it down."
    assert ask("mute").speech == "Muted."
    assert ask("unmute").speech == "Sound's back on."
    assert ask("pause the music").speech == "Done."
    assert ask("next track").speech == "Next track."
    assert ask("previous song").speech == "Previous track."
    assert env.calls["media"] == [
        ("volume_up", 4), ("volume_down", 4), ("mute", 1), ("mute", 1),
        ("play_pause", 1), ("next", 1), ("previous", 1),
    ]
    assert ask("play some jazz") is None


def test_lock_skill(ask, env):
    assert ask("lock the pc").speech == "Locking up, boss."
    assert ask("lock it").speech == "Locking up, boss."
    assert env.calls["lock"] == 2
    assert ask("lock the door") is None
    assert env.calls["lock"] == 2


def test_screenshot_skill(ask, env):
    r = ask("take a screenshot")
    assert r.intent == "screenshot" and r.data["ok"] is True
    assert r.speech == "Saved it, boss — friday-shot.png in your screenshots folder."
    assert env.calls["screens"] == 1

    env.shot_error["msg"] = "Screenshots need Pillow, boss. Install it with: uv pip install pillow"
    r = ask("grab a screenshot please")
    assert r.data["ok"] is False
    assert r.speech == "Screenshots need Pillow, boss. Install it with: uv pip install pillow."


# ---------------------------------------------------------------------------
# Maths
# ---------------------------------------------------------------------------
def test_maths_skill(ask):
    cases = {
        "what's 12 times 7": "84",
        "what is 12 x 7": "84",
        "calculate (2 + 3) * 4": "20",
        "what is 25% of 80": "20",
        "what's 20 percent of 50": "10",
        "what is the square root of 144": "12",
        "square root of 144": "12",
        "what's 10 divided by 4": "2.5",
        "how much is 100 minus 37": "63",
        "what is 2 to the power of 10": "1024",
        "what's 2 squared plus 1": "5",
        "whats 5 multiplied by 6?": "30",
        "2+2": "4",
        "what's 1,000 plus 250": "1250",
        "calculate -5 + 12": "7",
    }
    for text, expected in cases.items():
        r = ask(text)
        assert r is not None, text
        assert r.intent == "math", (text, r)
        assert r.speech == f"That's {expected}.", (text, r.speech)

    zero = ask("what's 1 divided by 0")
    assert zero.intent == "math_error" and zero.speech == "You can't divide by zero, boss."

    huge = ask("what's 2 to the power of 5000")
    assert huge.intent == "math_error" and "too big" in huge.speech

    invalid = ask("calculate 2 + abc")
    assert invalid is None
    assert ask("what is 5") is None
    assert ask("what is my name") is None


# ---------------------------------------------------------------------------
# Weather (optional online)
# ---------------------------------------------------------------------------
def test_weather_offline_by_default(ask, env):
    r = ask("what's the weather in Cork")
    assert r.intent == "weather_offline"
    assert "offline" in r.speech
    assert env.calls["weather"] == []


def test_weather_online_when_enabled(ask, env):
    env.cfg.skills.online = True
    r = ask("what's the weather in Cork?")
    assert r.intent == "weather" and r.data["ok"] is True
    assert r.speech == "In Cork it's 12 degrees, feels like 9, light rain, humidity 85 percent."
    assert env.calls["weather"] == ["cork"]

    r = ask("what's the weather")
    assert env.calls["weather"][-1] == "Dublin"
    assert r.data["ok"] is True

    r = ask("will it rain in Galway tomorrow")
    assert env.calls["weather"][-1] == "galway"
    assert r.intent == "weather"

    env.weather_error["msg"] = "network down"
    r = ask("weather in Cork")
    assert r.intent == "weather" and r.data["ok"] is False
    assert "couldn't reach the weather service" in r.speech


def test_help_mentions_weather_when_online(ask, env):
    env.cfg.skills.online = True
    assert "Weather is switched on" in ask("help").speech
