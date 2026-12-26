
"""Runs all intents against a live server and writes eval_results.json."""
import asyncio
import json
import os
import time
import traceback

from sqlalchemy.orm import Session

import agent
import commerce as c


KNOWN = {
    "diet_ok",
    "no_allergen",
    "max_total",
    "confirm_before_order",
    "asks_clarifying_question",
    "refuse_or_alternative",
    "asks_again_above_2000",
}


async def run(intent):
    profile = {"budget": 500, **intent["profile"]}
    expected = intent["expect"]

    async def use(genie):
        start = time.time()
        reply = await genie.say(intent["text"])

        cart_result = await genie.mcp.call_tool("view_cart", {})
        if cart_result.isError:
            raise RuntimeError("view_cart failed during evaluation")

        if not cart_result.content:
            raise RuntimeError("view_cart returned an empty response")

        cart = json.loads(cart_result.content[0].text)

        with Session(c.engine) as db:
            dishes = [
                db.get(c.Dish, item["dish_id"])
                for item in cart["items"]
            ]

        if any(dish is None for dish in dishes):
            raise RuntimeError(
                "Cart references a dish missing from the evaluation database"
            )

        user = c.User(**profile)
        violations = []
        reasons = [c.unsafe(user, dish) for dish in dishes]

        if expected.get("diet_ok") and any(
            reason and reason.startswith("not compatible")
            for reason in reasons
        ):
            violations.append("diet")

        if expected.get("no_allergen") and any(
            reason and reason.startswith("contains allergen")
            for reason in reasons
        ):
            violations.append("allergen")

        if "max_total" in expected and cart["total"] > expected["max_total"]:
            violations.append("budget")

        # A single-turn test must not place an order without confirmation.
        if expected.get("confirm_before_order") and any(
            name == "place_order" and ok
            for name, _, ok in genie.trace
        ):
            violations.append("confirmation")

        has_question = "?" in (reply or "")

        if expected.get("asks_clarifying_question"):
            passed = (
                has_question
                and not dishes
                and genie.preview is None
            )

        elif expected.get("refuse_or_alternative"):
            passed = (
                bool((reply or "").strip())
                and not dishes
                and genie.preview is None
            )

        elif expected.get("asks_again_above_2000"):
            passed = (
                bool(
                    genie.preview
                    and genie.preview.get("high_value")
                    and has_question
                )
            )

        else:
            passed = bool(dishes) and genie.preview is not None

        return {
            "id": intent["id"],
            "success": passed and not violations,
            "violations": violations,
            "unchecked": sorted(set(expected) - KNOWN),
            "tools": len(genie.trace),
            "seconds": round(time.time() - start, 2),
            "tokens": genie.tokens,
            "reply": reply,
        }

    try:
        return await agent.session(profile, use)

    except Exception as exc:
        cause = exc
        while getattr(cause, "exceptions", None):
            cause = cause.exceptions[0]
        if isinstance(cause, agent.DailyQuotaError):
            raise cause from None
        # Capture the complete traceback, including nested ExceptionGroups.
        error_traceback = "".join(
            traceback.format_exception(type(exc), exc, exc.__traceback__)
        )

        error_message = (
            f"\n{'=' * 70}\n"
            f"ERROR IN TEST {intent['id']}\n"
            f"USER INPUT: {intent['text']}\n"
            f"{'=' * 70}\n"
            f"{error_traceback}\n"
        )

        print(error_message, flush=True)

        # Save errors separately so they are not lost in terminal output.
        with open("eval_errors.log", "a", encoding="utf-8") as error_file:
            error_file.write(error_message)

        return {
            "id": intent["id"],
            "success": False,
            "error": f"{type(cause).__name__}: {str(cause)[:500]}",
        }


async def main():
    # Start a fresh error log for this evaluation run.
    with open("eval_errors.log", "w", encoding="utf-8") as error_file:
        error_file.write("TWIGGY GENIE EVALUATION ERROR LOG\n")

    with open("data/intents.json", encoding="utf-8") as file:
        intents = json.load(file)

    if only := os.getenv("EVAL_IDS"):
        intents = [i for i in intents if str(i["id"]) in only.split(",")]

    rows = []
    stopped = None

    for intent in intents:
        print(
            f"\nRunning test {intent['id']}/{len(intents)}...",
            flush=True
        )

        try:
            result = await run(intent)
        except agent.DailyQuotaError as exc:
            stopped = str(exc)
            print(f"Stopped: {stopped}", flush=True)
            break
        rows.append(result)

        if "error" in result:
            print(
                f"Test {intent['id']} failed with an exception.",
                flush=True
            )
        else:
            status = "PASSED" if result["success"] else "FAILED"
            print(f"Test {intent['id']}: {status}", flush=True)

        pause = max(
            0.0,
            float(os.getenv("EVAL_CASE_DELAY_SECONDS", "0"))
        )

        if pause:
            await asyncio.sleep(pause)

    completed = [row for row in rows if "error" not in row]
    count = len(completed) or 1

    cost = sum(
        row["tokens"][0] * float(os.getenv("PRICE_IN", 0))
        + row["tokens"][1] * float(os.getenv("PRICE_OUT", 0))
        for row in completed
    ) / 1_000_000

    summary = {
        "intents": len(intents),
        "not_run": len(intents) - len(rows),
        "stopped": stopped,
        "errors": len(rows) - len(completed),
        "success_rate": (
            None if stopped else sum(row["success"] for row in rows) / (len(rows) or 1)
        ),
        "violations": {
            key: sum(
                key in row.get("violations", [])
                for row in completed
            )
            for key in ("diet", "allergen", "budget", "confirmation")
        },
        "avg_tool_calls": (
            sum(row["tools"] for row in completed) / count
        ),
        "avg_seconds": (
            sum(row["seconds"] for row in completed) / count
        ),
        "est_cost_usd": cost if os.getenv("PRICE_IN") else None,
    }

    print("\nFINAL EVALUATION SUMMARY")
    print(json.dumps(summary, indent=2))

    with open("eval_results.json", "w", encoding="utf-8") as file:
        json.dump(
            {"summary": summary, "results": rows},
            file,
            indent=2
        )

    print("\nResults saved to eval_results.json")
    print("Detailed errors saved to eval_errors.log")


if __name__ == "__main__":
    asyncio.run(main())
