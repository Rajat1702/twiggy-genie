"""Confirmation and price-limit tests. No Gemini calls, no server."""
import unittest
from types import SimpleNamespace as N
import agent

def preview(over=False, total=200):
    return dict(confirmation_id="c1", restaurant="R", total=total, over_budget=over, high_value=False,
                items=[dict(name="Dal", quantity=1, unit_price=total)])

class MCP:
    def __init__(self, data): self.data, self.placed = data, 0
    async def list_tools(self): return N(tools=[])
    async def call_tool(self, name, args):
        if name == "place_order":
            self.placed += 1
            return N(content=[], isError=False, structuredContent=dict(order_id="o", status="PLACED", total=200))
        return N(content=[], isError=False, structuredContent=self.data)

async def setup(data, text="dinner"):
    mcp = MCP(data); g = agent.Genie(mcp)
    calls = iter([[{"id": "1", "function": {"name": "preview_order", "arguments": "{}"}}]])
    async def model(http, tools):
        return {"choices": [{"message": {"role": "assistant", "content": "ok", "tool_calls": next(calls, None)}}]}
    g._request_completion = model
    await g.say(text)
    return g, mcp

class Confirm(unittest.IsolatedAsyncioTestCase):
    async def test_yes_places_once(self):
        g, m = await setup(preview())
        await g.say("yes"); await g.say("yes")
        self.assertEqual(m.placed, 1)
    async def test_over_budget_needs_two_turns(self):
        g, m = await setup(preview(over=True))
        await g.say("yes"); self.assertEqual(m.placed, 0)
        await g.tool("place_order", {}); self.assertEqual(m.placed, 0)
        await g.say("yes"); self.assertEqual(m.placed, 1)
    async def test_other_message_expires_preview(self):
        g, m = await setup(preview())
        await g.say("show desserts"); await g.say("yes")
        self.assertEqual(m.placed, 0)
    async def test_spoken_limit(self):
        g, m = await setup(preview(total=343), "something under 300")
        await g.say("yes")
        self.assertEqual((g.preview, m.placed), (None, 0))
    def test_minutes_are_not_a_price(self):
        self.assertIsNone(agent.LIMIT.search("arrives within 30 minutes"))

if __name__ == "__main__":
    unittest.main()
