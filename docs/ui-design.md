# Aevora UI design

Aevora's prototype UI is built from reusable primitives rather than a replica of another operating system. The visual language uses a quiet dark/light surface, a mint system accent, generous focus states, and soft depth to make the workspace feel calm without becoming flat.

## Shared primitives

- `apps/ui/tokens.css` contains theme-aware color, typography, spacing, radius, and shadow variables.
- `apps/ui/components.css` contains buttons, cards, inputs, toggles, menus, notifications, and dialogs.
- `apps/ui/components.js` provides shared theme persistence and notifications.

## Interaction rules

- Every interactive control has a visible focus treatment.
- Light and dark mode use the same component markup and only swap tokens.
- Desktop applications open from the central registry, not from hand-maintained launcher lists.
- Search reports an offline or empty state instead of inventing content.
- Windows expose close, minimize, maximize, restore, focus, and pointer dragging.