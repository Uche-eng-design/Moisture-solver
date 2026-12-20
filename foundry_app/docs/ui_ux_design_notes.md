# UI/UX design notes

## Findings applied

- Keep system state and the next action visible; let users recognize available tasks instead of recalling tab names or hidden commands. This follows Nielsen Norman Group's usability heuristics for system status and recognition.
- Use semantic color roles consistently: surface, text, primary action, accent, and status. Pair colors deliberately instead of using color as decoration. This follows Material Design 3's color-role guidance.
- Keep normal text readable at a contrast ratio of at least 4.5:1, and provide a visible, high-contrast keyboard focus state. These are the W3C WCAG 2.2 contrast and focus principles used here as design targets.
- Duolingo research describes progress cues, prompt feedback, milestones, and customization, but also warns that gamification does not replace meaningful feedback and that competitive mechanics can make learning worse. The workbench uses short milestones and immediate completion feedback tied to actual imported data or calculations; it has no streaks, rankings, or punishment for stopping.
- Motion should show a real state or target. The hover animation points to the control under the pointer; it is one smooth, non-flashing line and stops when the pointer leaves. Keyboard focus uses a static ring.

## Palette

| Role | Color | Text contrast where used |
| --- | --- | --- |
| Main surface | `#F5F7F5` | — |
| Main text | `#19343B` | 12.2:1 on main surface |
| Supporting text | `#465C62` | 6.6:1 on main surface |
| Primary teal | `#126F68` | 5.6:1 on main surface |
| Gold accent | `#936000` | 5.0:1 on main surface |
| Primary button text | `#FFFFFF` | 6.0:1 on primary teal |
| Hero surface | `#0B5E58` | supporting hero text `#E0EFEB`: 6.4:1 |

The moving gold line switches to light gold over a teal-filled primary button so that the line remains visible there as well.

## Interface changes

- Start Here asks what the user wants to do, provides four visible task cards with plain-language explanations, and keeps specialist tools collapsed until requested.
- The three-step guide identifies the current state and the next useful task. It advances only when the corresponding data or result exists.
- Vent Results uses semantic metric cards and a restrained pass/review status treatment. Full numeric details remain visible; status color is accompanied by status text and an icon.
- Buttons have rounded corners, hover fill, a continuously moving gold perimeter arc, keyboard activation, and a static focus ring. Animation runs only while hovered and does not flash.

## Sources

- Material Design 3, [Color roles](https://m3.material.io/styles/color/the-color-system/)
- W3C WAI, [WCAG 2.2: contrast minimum](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) and [focus appearance](https://www.w3.org/WAI/WCAG22/Understanding/focus-appearance.html)
- Nielsen Norman Group, [10 usability heuristics](https://www.nngroup.com/articles/ten-usability-heuristics/)
- Loewen et al., [Systematic review of Duolingo research](https://doi.org/10.1080/09588221.2021.1933540)
- Fong et al., [When Gamification Spoils Your Learning](https://arxiv.org/abs/2203.16175)
