"""Write a short script in her voice: Gemini first, then the backup model,
then an offline script built from her own words. Every result is checked
against the script rules; failing AI results are rewritten up to N times.

Public entry point: write_script(question, answer, style, previous=None)
Returns a dict:
  status   "ok" | "crisis"
  script   {question, acknowledge, idea, invitation, pose}   (when ok)
  source   "ai" | "offline" | "mock"
  note     "" | "offline" | "ai_off" | "checks"   (a key the UI turns into Hebrew)
  problems list of rule problems left in the shown version (English, for logs)
"""
import json
import os
import random
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

FIELDS = ("question", "acknowledge", "idea", "invitation")
STYLES = ("story", "question", "tip", "softer", "shorter")
API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class QuotaError(Exception):
    """The model answered 429: no free requests left right now."""


class AIError(Exception):
    """Any other failure talking to the model (no internet, bad answer, ...)."""


class _BusyError(Exception):
    """503: the model is overloaded for a moment."""


class ScriptWriter:
    def __init__(self, res_dir, api_key=None):
        self.res = Path(res_dir)
        self.settings = self._json("settings.json")
        self.checks = self._json("prompts/checks.he.json")
        self.offline = self._json("prompts/offline.he.json")
        self.samples = self._json("demo/sample_script.json")["versions"]
        self.voice_guide = self._text("prompts/voice_guide.md")
        self.examples = self._load_examples()
        self.api_key = api_key
        self._offline_turn = 0

    # --- files -------------------------------------------------------------

    def _json(self, rel):
        return json.loads((self.res / rel).read_text(encoding="utf-8"))

    def _text(self, rel):
        path = self.res / rel
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def _load_examples(self):
        """Her posts, separated by a line with only '---'."""
        raw = self._text("prompts/examples.md")
        raw = re.sub(r"^\s*[A-Za-z]+:\s*$", "", raw, count=1, flags=re.MULTILINE)  # e.g. "texts:"
        parts = re.split(r"^\s*-{3,}\s*$", raw, flags=re.MULTILINE)
        return [p.strip() for p in parts if len(p.strip()) > 40]

    # --- public ------------------------------------------------------------

    def write_script(self, question, answer, style, previous=None):
        question = (question or "").strip()
        answer = (answer or "").strip()
        style = style if style in STYLES else "tip"
        if self.is_crisis(question + " " + answer):
            return {"status": "crisis"}
        user_text = question + " " + answer

        if self.settings.get("mock_ai") or os.getenv("APP_MOCK_AI") == "1":
            script = self._mock(question, previous)
            return self._result(script, "mock", "", self.find_problems(script, user_text, style))
        if not self.api_key:
            return self._offline_result(question, answer, style, "ai_off")

        # One time limit for the whole script; after it she gets the offline script.
        self._deadline = time.monotonic() + float(self.settings.get("total_seconds", 90))
        for model in self._models():
            try:
                script, problems = self._ai_with_rewrites(model, question, answer, style, previous, user_text)
                return self._result(script, "ai", "checks" if problems else "", problems)
            except QuotaError:
                continue  # try the backup model
            except AIError:
                break  # no internet or a broken answer: the backup will not help
        return self._offline_result(question, answer, style, "offline")

    # --- checks ------------------------------------------------------------

    @staticmethod
    def _norm(text):
        return " ".join(text.lower().split())

    def is_crisis(self, text):
        t = self._norm(text)
        return any(word in t for word in self.checks["crisis"])

    def find_problems(self, script, user_text, style):
        """Rule problems, as short English sentences the model can act on."""
        problems = []
        missing = [f for f in FIELDS if not str(script.get(f, "")).strip()]
        if missing:
            problems.append(f"Empty fields: {', '.join(missing)}.")
        all_text = " ".join(str(script.get(f, "")) for f in FIELDS)

        if re.search(r"\d", all_text):
            problems.append("Contains digits. Write numbers as words, or leave them out.")
        if re.search(r"[/\\]", all_text):
            problems.append("Contains a slash. Use plural forms instead of slashes.")
        if "!" in all_text:
            problems.append("Contains an exclamation mark. Use calm full stops.")
        if "#" in all_text or "@" in all_text:
            problems.append("Contains a hashtag or @ sign.")
        if re.search("[\U0001F000-\U0001FAFF☀-➿️]", all_text):
            problems.append("Contains emojis.")
        if re.search(r"[א-ת]\.[א-ת]|[א-ת][\"״][א-ת]", all_text):
            problems.append("Contains an abbreviation. Write the words in full.")

        allowed = self._norm(user_text)
        t = self._norm(all_text)
        found = [w for w in self.checks["banned"] if w in t and w not in allowed]
        if found:
            problems.append("Uses words that are not allowed (weight, diet, diagnosis, "
                            "promises or sales talk). Remove that topic entirely.")

        s = self.settings
        q_words = len(str(script.get("question", "")).split())
        if q_words > s["question_max_words"]:
            problems.append(f"The question has {q_words} words; use at most {s['question_max_words']}.")
        total = len(all_text.split())
        low = s["word_min"] - s["word_slack"]
        high = (s["word_min"] + 5 if style == "shorter" else s["word_max"]) + s["word_slack"]
        if not low <= total <= high:
            problems.append(f"The script has {total} words in total; it must have "
                            f"{s['word_min']} to {s['word_max']}.")
        if "?" not in str(script.get("invitation", "")):
            problems.append("The invitation must end by asking the listener a question.")
        return problems

    # --- AI ----------------------------------------------------------------

    def _models(self):
        main, dev = self.settings["main_model"], self.settings["dev_model"]
        return [dev, main] if self.settings.get("use_dev_model_first") else [main, dev]

    def _ai_with_rewrites(self, model, question, answer, style, previous, user_text):
        request = self._request_text(question, answer, style, previous)
        best, best_problems = None, None
        tries = 1 + int(self.settings["max_rewrites"])
        for i in range(tries):
            if best is not None:
                request = (self._request_text(question, answer, style, previous)
                           + "\n\nYour last version:\n" + json.dumps(best, ensure_ascii=False)
                           + "\n\nFix these problems and keep everything else:\n- "
                           + "\n- ".join(best_problems))
            try:
                script = self._call(model, request, temperature=1.0 if previous else 0.8)
            except (QuotaError, AIError):
                if best is None:
                    raise
                break  # keep the best version we already have
            problems = self.find_problems(script, user_text, style)
            if best is None or len(problems) < len(best_problems):
                best, best_problems = script, problems
            if not problems:
                break
        return best, best_problems

    def _system_text(self):
        examples = random.sample(self.examples, min(len(self.examples), int(self.settings["examples_per_request"])))
        parts = [
            "You write a script of about twenty seconds that a Hebrew-speaking emotional-eating "
            "coach will read aloud in her own voice, over a comic drawing of herself. "
            "Write in natural spoken Hebrew, in her style, as described in the guide below.",
            "Structure, 45 to 55 words in total: question (shown on screen, at most 10 words), "
            "acknowledge (one sentence of understanding), idea (one idea in two or three short "
            "sentences), invitation (one gentle invitation to notice something, ending with a "
            "question back to the listener).",
            "She speaks about herself in first person feminine and addresses the audience in plural.",
            "Never include: weights, calories, BMI, clothing sizes, diet advice, weight-loss "
            "promises, diagnoses, guilt, fear, promises of results, or her personal weight or "
            "diet history unless it is in her own words below. Never invent facts or stories "
            "about her or her clients. Use only what she wrote.",
            "Ready to read aloud: no slashes, no abbreviations, no digits, no emojis, no "
            "hashtags, no exclamation marks.",
            "pose: pick the drawing that fits best: " + ", ".join(self.settings["poses"]) + ".",
            "# Her style guide\n" + self.voice_guide,
        ]
        if examples:
            parts.append("# Some of her own posts, for voice only. Do not reuse their stories or details.\n\n"
                         + "\n\n---\n\n".join(examples))
        return "\n\n".join(parts)

    @staticmethod
    def _request_text(question, answer, style, previous):
        text = (f"The question people ask her: {question}\n"
                f"Her answer, in her own words: {answer}\n"
                f"Delivery style: {style}")
        if previous:
            text += ("\n\nShe asked for a different version. Do not repeat this one:\n"
                     + json.dumps(previous, ensure_ascii=False))
        return text

    def _call(self, model, user_text, temperature):
        """One request. A busy model (503) is retried after growing pauses:
        waiting a little is fine for her, falling back to offline is a last resort."""
        for pause in (3, 8, 15):
            try:
                return self._call_once(model, user_text, temperature)
            except _BusyError:
                if self._time_left() < pause + 10:
                    raise QuotaError() from None
                time.sleep(pause)
        try:
            return self._call_once(model, user_text, temperature)
        except _BusyError:
            raise QuotaError() from None

    def _time_left(self):
        return getattr(self, "_deadline", time.monotonic() + 3600) - time.monotonic()

    def _call_once(self, model, user_text, temperature):
        timeout = min(float(self.settings["request_timeout_seconds"]), self._time_left())
        if timeout < 5:
            raise QuotaError()  # out of time: go to the backup or the offline script
        body = {
            "systemInstruction": {"parts": [{"text": self._system_text()}]},
            "contents": [{"role": "user", "parts": [{"text": user_text}]}],
            "generationConfig": {
                "temperature": temperature,
                # Less thinking: answers in about twenty seconds instead of a minute.
                "thinkingConfig": {"thinkingLevel": self.settings.get("thinking_level", "low")},
                "responseMimeType": "application/json",
                "responseSchema": {
                    "type": "OBJECT",
                    "properties": {
                        "question": {"type": "STRING"},
                        "acknowledge": {"type": "STRING"},
                        "idea": {"type": "STRING"},
                        "invitation": {"type": "STRING"},
                        "pose": {"type": "STRING", "enum": list(self.settings["poses"])},
                    },
                    "required": ["question", "acknowledge", "idea", "invitation", "pose"],
                    "propertyOrdering": ["question", "acknowledge", "idea", "invitation", "pose"],
                },
            },
        }
        req = urllib.request.Request(
            API_URL.format(model=model),
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": self.api_key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            if err.code == 429:
                raise QuotaError() from None
            if err.code == 503:
                raise _BusyError() from None
            if err.code == 404:  # model name retired: the backup may work
                raise QuotaError() from None
            raise AIError(f"http {err.code}") from None
        except TimeoutError:  # slow model: the faster backup may still answer
            raise QuotaError() from None
        except urllib.error.URLError as err:
            if isinstance(err.reason, TimeoutError):
                raise QuotaError() from None
            raise AIError("no connection") from None
        except OSError as err:
            raise AIError(type(err).__name__) from None
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            script = json.loads(text)
        except (KeyError, IndexError, ValueError):
            raise AIError("unreadable answer") from None
        return self._clean(script)

    def _clean(self, script):
        out = {f: " ".join(str(script.get(f, "")).split()) for f in FIELDS}
        if out["question"] and not out["question"].endswith("?"):
            out["question"] = out["question"].rstrip(".") + "?"
        pose = script.get("pose")
        out["pose"] = pose if pose in self.settings["poses"] else "listen"
        return out

    # --- offline and mock --------------------------------------------------

    def offline_script(self, question, answer, style):
        """Same structure, no AI: her own words plus a fixed opening and closing."""
        turn = self._offline_turn
        self._offline_turn += 1
        ack = self.offline["acknowledge"][style]
        inv = self.offline["invitation"][style]
        q = question.strip().rstrip(".!")
        if q and not q.endswith("?"):
            q += "?"
        idea = re.sub(r"[/\\!#\d]+", " ", answer)
        idea = " ".join(idea.split()).rstrip(".,")
        if idea:
            idea += "."
        return {
            "question": q,
            "acknowledge": ack[turn % len(ack)],
            "idea": idea,
            "invitation": inv[turn % len(inv)],
            "pose": self.offline["pose"][style],
        }

    def _offline_result(self, question, answer, style, note):
        script = self.offline_script(question, answer, style)
        return self._result(script, "offline", note, [])

    def _mock(self, question, previous):
        time.sleep(1.0)  # feel the waiting state while building the UI
        index = 0
        if previous:
            index = next((i + 1 for i, v in enumerate(self.samples) if v["idea"] == previous.get("idea")), 1)
        script = dict(self.samples[index % len(self.samples)])
        if question:
            script["question"] = question
        return self._clean(script)

    @staticmethod
    def _result(script, source, note, problems):
        return {"status": "ok", "script": script, "source": source, "note": note, "problems": problems}


def make_writer(res_dir):
    return ScriptWriter(res_dir, api_key=os.getenv("GEMINI_API_KEY") or None)
