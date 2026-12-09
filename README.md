# pfa-week02 — Overlap Resolver

## What I built and why (Path B)

My first version of this assignment was another random spawner, and Isaac pointed out that it stayed too close to my A1. Both tools *made* random objects. So I changed the problem.

While testing the spawner, I kept running into the same thing: the random objects overlapped each other. My first fix just deleted every object that overlapped, which is also why I could never get the number of objects I asked for. Then I realised that overlapping objects are a real problem in any scene, not only in mine. When you block out a room, scatter props or import assets, things end up inside each other and you have to pull them apart by hand.

So **Overlap Resolver** doesn't create anything. It works on objects that are **already in your scene**: it finds the ones that intersect, shows you where they are, and pushes them apart with the smallest move possible.

This is a different kind of problem from A1:

- **A1 created new objects.** This tool reads and moves **the artist's own objects**, so it has to be careful. It never deletes them, it keeps their hierarchy, and one Ctrl+Z puts everything back.
- **A1 treated every object on its own.** This tool is about **how objects relate to each other**. It checks every pair, chains overlaps into groups (if A hits B and B hits C, that's one group), and repeats the push until nothing overlaps, because moving A out of B can push it into C.

## How to run

1. Open Maya (I used Maya 2025).
2. Open **Windows → General Editors → Script Editor** and go to the **Python** tab.
3. **File → Load Script…**, choose `overlap_resolver.py`, then press **Ctrl+Enter**.
4. The **Overlap Resolver** window opens.

To get a messy test scene quickly, run `random_spawner_gui.py` (my first version, see below) and press **Spawn**. It makes plenty of overlaps.

## How to use it

| Control | What it does |
|---|---|
| **Check: Selected objects / All objects in scene** | Which objects to look at. Selected groups move as one piece, so a chair made of many parts stays together. |
| **Move groups as one piece** | On by default, so a grouped chair isn't pulled apart from its own legs. Untick it to check every object inside groups separately. If you select just **one** group, the objects inside it are checked automatically. |
| **Keep on ground** | On by default. Objects are only pushed sideways (X/Z), so nothing ends up floating or under the floor. Turn it off to allow pushing up and down too. |
| **Gap** | Extra space to leave between objects after separating them. |
| **Passes** | How many times to repeat the push. Crowded scenes need more. |
| **Find overlaps** | Draws a red box around every overlapping object, selects them, and prints each group in the Script Editor. Nothing is moved. |
| **Resolve overlaps** | Moves the overlapping objects apart and prints how far each one moved. |
| **Clear markers** | Deletes the red boxes. |
| **Undo** | Same as Ctrl+Z. |

**Locked objects stay put.** If an object has a locked Translate channel (a wall, for example), the tool treats it as fixed and moves the other objects away from it instead.

## The two habits

- **One-step undo:** Find, Resolve and Clear each run inside their own `undoInfo` chunk, closed in a `finally:` block, so even an error can't leave the undo queue open. One Ctrl+Z after Resolve puts every object back where it was.
- **Delete only what the tool made:** the only things this tool ever deletes are its own red marker boxes. They all live under one group, `overlapResolver_markers`, which carries a tag attribute (`overlapResolverTag`). Clear checks for that tag before deleting, so a user object that happens to have the same name is safe. The tool also skips its own markers when it checks for overlaps.

## Stranger test

I'm filling this in after testing in a fresh scene:

| Test | Expected | Result |
|---|---|---|
| Nothing selected, press Find | Message asking me to select something | ✓ Showed "Nothing selected. Select some objects, or switch to 'All objects in scene'." |
| Scene with a camera and lights selected | They're ignored, only meshes are checked | |
| Everything inside one group (the spawner's `randomSpawn_grp`), All objects, groups as one piece | One piece, so nothing to check. Untick the box, or select the group, to check the objects inside it | ✓ With the box unticked: "Checked 24 objects: 11 overlapping in 5 group(s)." Resolve: "Moved 11 object(s) in 2 pass(es). Nothing overlaps now." |
| Two cubes that only touch, don't overlap | "No overlaps" | |
| A group (e.g. a chair of several parts) overlapping a table | The chair moves as one piece | |
| A locked wall with boxes inside it | The wall stays, the boxes move out | |
| Resolve, then Ctrl+Z once | Everything goes back in one step | ✓ One Ctrl+Z put every moved object back (and the red boxes from Find came back). A second Ctrl+Z undid Find and removed the boxes. |
| Run Resolve twice | The second run says nothing overlaps | ✓ Second press: "nothing overlaps, nothing moved." |
| Someone else's scene | | |

## What didn't work

- **Bounding boxes aren't the real shape.** The tool compares the box around each object, not the actual surface. A sphere and a cube can be marked as overlapping when their corners meet but the meshes don't touch, and a rotated long object gets a big box and gets pushed further than it needs to. Checking real mesh intersection would be the next step.
- **Find, then Resolve, can lose the selection.** Find selects the overlapping objects, but when I clicked in the viewport afterwards, the selection was cleared, so Resolve said "Nothing selected." The tool didn't crash and told me why, but it confused me during testing. Using **All objects in scene** avoids it. A better version would remember what Find found.
- **My two scripts broke each other.** Maya's Script Editor runs every script in one shared space. My spawner and this tool both had a setting called `TAG_ATTR`, so re-running the spawner made the resolver skip every object. I fixed it by giving all of the resolver's names an `OR_` prefix.
- **Crowded scenes take several passes.** Pushing one object out can push it into another. With "Keep on ground" on and a locked object in a tight corner, some pairs can't be separated, and the tool tells me how many are left instead of pretending it worked.

## Files

| File | What it is |
|---|---|
| `overlap_resolver.py` | **The tool for this assignment** |
| `random_spawner_gui.py` | My first version (a random spawner). I kept it because its overlap-deleting code became the starting point for this tool, and it's handy for making test scenes. |
| `conversation.md` | My conversation with Claude, including the wrong turns and this revision |

## Demo

[Watch the Assignment 2 demo](https://youtu.be/kl83Qo7fleA)
