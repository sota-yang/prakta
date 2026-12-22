from prakta_demo import agents, setup
from prakta_demo.replay import MODEL
from prakta_demo.world import Seed, settle


async def test_a_queued_reply_answers_the_owner(seed: Seed) -> None:
    await setup.seed(seed)
    await agents.seed(seed)
    MODEL.say("你好，我在。")
    delivery = await seed.container.routing.owner_message("在吗", agent_id="main")
    await settle(seed, delivery.conversation_id)
    page = await seed.container.sessions.entry_page(delivery.conversation_id)
    texts = [entry.get("text") for entry in page["items"]]
    assert "在吗" in texts and "你好，我在。" in texts
