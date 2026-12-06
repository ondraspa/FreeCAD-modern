<a href="https://freecad.org"><img src="/src/Gui/Icons/freecad.svg" height="100px" width="100px"></a>

# FreeCAD-modern

### A Modern UX Fork of FreeCAD

`FreeCAD-modern` is a usability-focused fork of [FreeCAD](https://github.com/FreeCAD/FreeCAD) built to deliver the compact desktop interface, visual clarity, and everyday modeling speed expected from other top CAD software — while keeping **100% compatibility with upstream FreeCAD `.FCStd` files** and leaving the classic FreeCAD layout available at any time.

---

## What Makes This Fork Different

`FreeCAD-modern` layers modern desktop CAD ergonomics directly on top of FreeCAD's parametric kernel, without changing file formats or breaking existing projects:

* **Compact Modern Desktop Interface**
  * Context-aware **Command Ribbon** (Features, Sketch, Reference, Evaluate, Assembly, Drawing) sized for compact desktop viewports, paired with curated **Modern CAD** (Dark) and **Modern CAD Light** preference packs and vector icon styling.
  * Viewport overlays inspired by workflows in other top CAD software: **Heads-Up View Bar**, **Confirmation Corner**, **Context Mini-Toolbar**, **Selection Breadcrumbs**, **`S` Shortcut Bar**, **`Shift+Space` View Orientation Popover** (3×3 orthographic/axonometric grid plus Normal To, Fit All, and Section Cut, while keeping `Space` for Hide/Show), and **Mouse Gestures**.
* **Everyday Speed & Viewport Inspection**
  * **Real-Time Capped 3D Section View**: replaces hollow clipping with GPU clipping plus live tessellation-sliced solid cut-face caps, per-body pastel tinting, diagonal hatching, crisp outlines, an interactive 3D drag arrow gizmo, `XY / XZ / YZ / Pick Face / Flip` pills, typed offset and tilt controls, and 1-click **Freeze Section**.
  * **3D Selection Filter Bar (`Alt+F`) & Topology Pickers**: floating filter pill (`Faces (X)`, `Edges (E)`, `Vertices (V)`, `Bodies (B)`, `Esc` to clear) that suspends automatically during Sketch edits and task dialogs, paired with context **Select Edge Loop** and **Select Coplanar Faces**.
  * **Mass Properties & 3D Center of Mass**: 1-click **Mass Properties** and toggleable 3D **Center of Mass** crosshair glyph on the **Evaluate** ribbon, plus live solid `Volume / Mass / Area / CoM` chips and a `Mass…` shortcut inside the expanded **Quick Measure HUD**.
  * **Command Search (`Alt+C` / `Ctrl+K` / `Cmd+K` or top-right `⌕`)**: fuzzy search across commands, tooltips, and common CAD terminology.
  * **Floating Quick Measure HUD**: live bottom-right measurement pill for selected faces, edges, vertices, and bodies, expanding to show `ΔX / ΔY / ΔZ` or solid mass/CoM properties with click-to-copy.
  * **Isolate & Hover-Hide (`Y` / `Shift+Y`)**: isolate selected parts in `Hidden` or `Transparent` context modes with clean visibility restore, or tap `Y` over any part to hide it and `Shift+Y` to restore.
  * **Select Other (`` ` `` or `G, G`)**: cycle through overlapping faces and hidden geometry directly under the cursor.
* **Faster 2D Sketching**
  * **Sticky Magnetic Snapping**: persistent inference guides, endpoint/midpoint/quadrant/intersection capture, and drag hysteresis so snaps stay locked cleanly.
  * **Shaded Closed Sketch Contours**: live translucent shading of closed sketch profiles (darker for nested loops, 1-click toggle) with clickable multi-contour sub-regions so one master sketch can drive multiple Pads and Pockets.
  * **Live Open-Gap & T-Junction Diagnostics**: highlights unconnected endpoints with amber rings and T-junctions with red diamonds (auto-suppressed while actively drawing), paired with a floating pill offering **Zoom** and 1-click **Fix Gaps** to add missing coincident constraints.
  * **1-Click Convert Entities & Break External Link**: project pre-selected 3D edges or whole face boundary loops directly as defining sketch geometry (rendered in teal, distinct from purple reference curves), with 1-click detach to independent editable geometry.
  * **Interactive Sketch Linear & Circular Patterns**: live ghost-preview pattern tools with draggable translucent parameter pills (`Count`, `Spacing`/`Span`, `Angle`, `Flip`, `Equal`, and optional auto-constraints).
  * **Auto-Constrained Offset & Power-Trim Swipe Trail**: Sketch Offset defaults to adding offset constraints in Modern CAD packs and adds **Bi-directional** and **Cap ends** toggles; hold-and-drag Trim renders a visible live cut trail, paired with **Trim to Construction** (`J`) and high-contrast sketch state colors.
  * **Light Translucent Dimension & Expression Editors**: frameless, draggable, semi-transparent inline pills with icon-only actions (`✓`, `✕`, `R/Ø`, Reference, optional Name) instead of bulky `OK`/`Cancel` dialogs.
  * **Single-Key Sketcher Hotkeys** (scoped to `Modern CAD` / `Modern CAD Light`): `L` Line, `C` Circle, `R` Rectangle, `Q` Construction, `T` Trim, `I` Coincident, `M` Symmetric, alongside `D` Dimension, `H`, `V`, and `E`.
* **Direct 3D Editing, Smart Diagnostics & Modeling**
  * **Instant3D Direct Drag Handles & Inline Callout**: enabled by default on the Features ribbon so you can drag Pad, Pocket, Revolution, Hole, Fillet, and Chamfer dimensions directly in 3D or click the floating translucent callout for exact input.
  * **Fillet & Chamfer Max-Radius Safety Net**: when an edge radius/size fails, highlights the exact failing edge(s) in crimson in 3D and in the selection list, probes the maximum valid radius, and shows an inline recovery bar (`[Use Max mm]` / `[Drop Edge]`).
  * **Plain-Language Error Assistant**: translates cryptic geometry-kernel recompute errors into actionable plain-language banners and Model Tree hover tooltips with 1-click guided fixes (open sketch with gap diagnostics, enable `Allow Compound`, adopt into active Body, jump to Fillet/Chamfer Safety Net, or launch Reference Repair).
  * **Seamless Body Adoption & Spacing-First Patterns**: loose root sketches selected for Pad, Pocket, or Revolution are adopted cleanly into the active Body without blocking copy prompts, and PartDesign Linear Patterns default to intuitive instance-to-instance `Spacing` with clickable per-instance skip markers.
  * **Show Final Ghost Preview**: display a translucent ghost of the final body while editing earlier features in the history tree.
* **Assembly & Topology Ergonomics**
  * **Smart Mate Accelerators & Width / Center Mate**: live hover mate-connector coordinate triads with `Shift`-to-Lock, 1-click **Fastened (Lock All)**, **Flip Z**, **Rotate 90°**, **Width / Center Mate** (symmetrically centers a component between two parallel faces using native Assembly Distance joints), and **Assembly Replicate** to auto-mate repeated hardware into matching holes in one step.
  * **`Ctrl+Drag` Quick Duplicate & Interactive Exploded View Bar**: hold `Ctrl` while dragging any assembly component (including grounded parts) to clone a linked `App::Link` instance and place it in one undoable move; scrub any Exploded View smoothly from `0%–100%` with **Play / Pause**, **Collapse**, and 1-click **Send to Drawing**.
  * Component degree-of-freedom status indicators in the Model Tree and **Interference Detection**.
  * **Rollback Bar** and missing-reference diagnostics with ghost visualization to inspect and recover from topology changes cleanly.
* **Parametrics, Configurations & Model Tree Clarity**
  * **Collapsible `Variables` Drawer (`App::VarSet`) & `#name` Autocomplete**: create, inline-edit, and delete native document variables directly in the Model pane with live recompute, and type `#` in any expression box to autocomplete `#name = value (VarSet.name)`.
  * **Visual `Configurations` Drawer**: capture and switch named design variants directly in the Model pane (updating `App::VarSet` dimensions and native feature/joint `Suppressed` flags in one click), stored natively inside a standard `App::VarSet` for 100% `.FCStd` compatibility.
  * **Dynamic Parent/Child Reference Arrows**: hover any feature in the Model Tree to highlight upstream parents (blue) and downstream children (violet) with curved gutter arrows (toggleable via `Tree Settings`).
* **Studio Visuals & 2D Production Drawings**
  * **Quick Appearance & Material Swatch Drawer + Studio Lighting Presets**: toggleable translucent right-side swatch panel (from the Heads-Up View Bar or Evaluate ribbon) with 12 realistic engineering materials (metals, plastics, clear acrylic, rubber) that update `ShapeAppearance` and sync density directly into Mass Properties and Quick Measure, a per-face **Face Brush** painter, and 1-click **Studio / Technical / Draft** lighting presets.
  * **Smart Hole Callouts, Auto-Balloons & 1-Click Production Export Pack**: Hole Callouts deduplicate concentric edges to count matching patterned holes (`4X Ø9.0 THRU`) and snap the leader arrow directly to the clicked hole rim; **Auto-Balloon** aligns BOM-linked callouts along interactive Magnetic Lines; and **Export Pack** exports **PDF + DXF + STEP + STL + BOM CSV** into one folder in a single step.
* **Full Upstream Compatibility**
  * Opens and saves standard `.FCStd` documents.
  * Switch between **Modern CAD**, **Modern CAD Light**, and **FreeCAD Classic** anytime via `Edit → Preferences → General → Preference Packs`.

---

## How to Build and Run

The fastest cross-platform way to build and run `FreeCAD-modern` on **Linux**, **macOS (Apple Silicon & Intel)**, or **Windows** is with [Pixi](https://pixi.sh/), which automatically installs all required compilers, Qt 6, OpenCASCADE, Coin3D, and Python dependencies in a local project environment.

### 1. Install Pixi

* **macOS / Linux**:
  ```bash
  curl -fsSL https://pixi.sh/install.sh | sh
  ```
* **Windows (PowerShell)**:
  ```powershell
  iwr -useb https://pixi.sh/install.ps1 | iex
  ```

### 2. Clone, Configure, and Build

```bash
git clone https://github.com/ondraspa/FreeCAD-modern.git
cd FreeCAD-modern
pixi run configure
pixi run build
```

> [!NOTE]
> The first build compiles FreeCAD from source and may take 15–45 minutes depending on your CPU core count. Subsequent incremental builds after pulling updates typically take seconds to a couple of minutes.

### 3. Launch FreeCAD-modern

```bash
pixi run freecad
```

On **macOS**, `pixi run freecad` automatically prepares and opens `build/relWithDebInfo/FreeCAD.app` via macOS LaunchServices so macOS bundle integrations (including 3Dconnexion Navigation Framework) work out of the box.

On first launch with a fresh profile, `FreeCAD-modern` automatically enables the **Modern CAD** preference pack. If you already have an existing FreeCAD configuration on your machine, apply the pack manually via:

`Edit → Preferences → General → Preference Packs → Apply "Modern CAD"` (or `"Modern CAD Light"`).

To launch with a clean isolated profile without touching your existing FreeCAD settings (Linux / macOS):

```bash
HOME=/tmp/freecad-modern-profile pixi run freecad
```

### 4. Build or Download a Debian Package for Ubuntu / Linux Mint (`.deb`)

On Ubuntu 22.04/24.04+ or Linux Mint 21/22+, after running `pixi run build`, you can generate a self-contained `.deb` installer that installs under `/opt/freecad-modern` (coexisting cleanly alongside upstream FreeCAD):

```bash
pixi run package-deb
sudo apt install ./dist/freecad-modern_*.deb
```

You can also trigger the **Package Ubuntu / Linux Mint (.deb)** GitHub Actions workflow (`.github/workflows/package-deb.yml`) or push a `v*-deb` tag to build, verify with `apt-get install`, and publish the `.deb` directly to GitHub Releases.

Then launch **FreeCAD-modern** from your application menu or run `freecad-modern` in a terminal.

### 5. Run Automated Tests (Optional)

```bash
pixi run test
```

For manual CMake builds without Pixi, see the upstream [Developers Handbook – Getting Started](https://freecad.github.io/DevelopersHandbook/gettingstarted/).

---

## About Upstream FreeCAD

`FreeCAD-modern` is built on top of open-source [FreeCAD](https://www.freecad.org), a cross-platform parametric 3D modeler powered by **OpenCASCADE**, **Coin3D**, **Python**, and **Qt**:

[Website](https://www.freecad.org) •
[Documentation](https://wiki.freecad.org) •
[Forum](https://forum.freecad.org/) •
[Upstream Git repository](https://github.com/FreeCAD/FreeCAD) •
[Developers Handbook](https://freecad.github.io/DevelopersHandbook/)

### Contributing

Read the [contribution process](CONTRIBUTING.md) and the [contributor guidelines](contrib/guidelines/README.md) before submitting changes.

---

<p>Upstream FreeCAD receives infrastructure support from
  <a href="https://www.digitalocean.com/">
    <img src="https://opensource.nyc3.cdn.digitaloceanspaces.com/attribution/assets/SVG/DO_Logo_horizontal_blue.svg" width="91px">
  </a> and <a href="https://www.kipro-pcb.com/">KiCad Services Corp.</a>
</p>
