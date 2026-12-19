import json
from pathlib import Path
from cladblock.lists import compile_snapshot
from cladblock.addon import inject

engine = compile_snapshot(json.loads(Path(".build/filters.json").read_bytes()),
                          custom="www.youtube.com###sample")
print(inject("""<!doctype html><html><head><script>
window.ytInitialPlayerResponse = {playerAds: [1], adSlots: [2], adPlacements: [3], title: 'original'};
const p = window.ytInitialPlayerResponse;
window.fixtureResult = [p.playerAds === undefined, p.adSlots === undefined,
                        p.adPlacements === undefined, p.title];
</script></head><body><div id="sample">ad</div></body></html>""",
             "https://www.youtube.com/watch?v=fixture", engine))
