# Icons

Application icons use Quasar’s Material Icons font through `quasar.QIcon(name=...)`.
The `.app-icon` CSS class supplies the theme’s teal accent where appropriate.

| UI use | Source | Reference in code |
| --- | --- | --- |
| Browse directories/projects | Quasar Material Icons font | `folder_open` |
| Rotation settings | Quasar Material Icons font | `tune` |
| Play rotation | Quasar Material Icons font | `play_arrow` |
| Pause rotation | Quasar Material Icons font | `pause` |
| Open/return a detached panel | Quasar Material Icons font | `open_in_new` (rotated for return) |
| Close a panel tab | NIM tab renderer | `×` |
| View controls help | Quasar Material Icons font | `help_outline` |
| Application settings | Quasar Material Icons font | `settings` |
| SWAXS spinbox arrows | Quasar Material Icons font | `arrow_drop_up` / `arrow_drop_down` |
| Lock/unlock approximate SWAXS X | Quasar Material Icons font | `lock` / `lock_open` |
| Set slice position to middle | Quasar Material Icons font | `vertical_align_center` (rotated 90°) |
| Copy crop coordinates | Quasar Material Icons font | `content_copy` |
| Reset crop / refresh directory | Quasar Material Icons font | `refresh` |
| Open/close Slice | Quasar Material Icons font | `visibility` / `visibility_off` |
| Pin SWAXS curve | Quasar Material Icons font | `push_pin` |
| Export panel image | Quasar Material Icons font | `file_download` |
| Parent directory | Quasar Material Icons font | `arrow_upward` |

Icon calls are in `ui.py`, `workspace.py` and `scattering/ui.py`.
The tab renderer is in `workspace.py`. Dockview supplies group controls.
