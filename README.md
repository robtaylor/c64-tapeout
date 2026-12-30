# Die shots

Reference photographs of C64 chips. This branch shares no history with `main`,
and the images are stored in Git LFS, so cloning or building `main` does not
download them. Nothing in the project reads these files.

To get the images (about 710 MB):

```bash
git worktree add ../die-shots reference/die-shots
git -C ../die-shots lfs pull
```

| File | Size | Shows |
|---|---|---|
| `6569R3.tif` | 20000 × 20000 | VIC-II 6569R3, whole die |
| `filter_q15_50percent.jpg` | 4497 × 2828 | Stitched micrograph, 10 µm scale bar. Probably part of the SID's analogue filter, judging by the file name |
| `filterdetail1_q15.jpg` to `filterdetail3_q15.jpg` | 2048 × 1536 | Close-ups, apparently of the same circuit |

## Source and licence

**Not recorded.** The images carry no author or licence. `6569R3.tif` was saved
from Photoshop in April 2011. Don't assume they can be reused. If you know where
any of them came from, add it here.
