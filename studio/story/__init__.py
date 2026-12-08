"""Story engine v2 for vertical series.

genres      the 14 genres (studio/story/genres/*.json): look, speech, tropes, season ladder, camera mix, voices
prompts     what we ask meta.ai's chat: pitches, the series bible, the season outline, an episode, script fixes
writers     the chat itself (one conversation per series, continued across worker turns by its URL)
parse       answers -> data, by the shape of each field rather than its column
prompting   one shot's video prompt, grown from short to long sentences up to meta.ai's limit
faces       picking frames: the clearest face for a character, the emptiest frame for a place
engine      the stepwise worker: series set-up, then each episode one unit per turn (resumable)
fake_meta   canned chat answers and stock clips, so the whole path runs offline in tests"""
