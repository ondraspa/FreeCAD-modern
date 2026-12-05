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
* **Everyday Speed & Viewport Navigation**
  * **Command Search (`Alt+C` / `Ctrl+K` / `Cmd+K` or top-right `⌕`)**: fuzzy search across commands, tooltips, and common CAD terminology.
  * **Floating Quick Measure HUD**: live bottom-right measurement pill for selected faces, edges, vertices, and bodies, expanding to show `ΔX / ΔY / ΔZ` with click-to-copy.
  * **Isolate & Hover-Hide (`Y` / `Shift+Y`)**: isolate selected parts in `Hidden` or `Transparent` context modes with clean visibility restore, or tap `Y` over any part to hide it and `Shift+Y` to restore.
  * **Select Other (`` ` `` or `G, G`)**: cycle through overlapping faces and hidden geometry directly under the cursor.
* **Faster 2D Sketching**
  * **Sticky Magnetic Snapping**: persistent inference guides, endpoint/midpoint/quadrant/intersection capture, and drag hysteresis so snaps stay locked cleanly.
  * **Shaded Closed Sketch Contours**: live translucent shading of closed sketch profiles (darker for nested loops, 1-click toggle) with clickable multi-contour sub-regions so one master sketch can drive multiple Pads and Pockets.
  * **Trim to Construction**: keep trimmed curve segments as dashed construction geometry (`J`) instead of deleting them, preserving downstream constraints.
  * **Light Translucent Dimension & Expression Editors**: frameless, draggable, semi-transparent inline pills with icon-only actions (`✓`, `✕`, `R/Ø`, Reference, optional Name) instead of bulky `OK`/`Cancel` dialogs.
  * **Single-Key Sketcher Hotkeys** (scoped to `Modern CAD` / `Modern CAD Light`): `L` Line, `C` Circle, `R` Rectangle, `Q` Construction, `T` Trim, `I` Coincident, `M` Symmetric, alongside `D` Dimension, `H`, `V`, and `E`.
* **Direct 3D Editing & Feature Previews**
  * **Instant3D Direct Drag Handles & Inline Callout**: enabled by default on the Features ribbon so you can drag Pad, Pocket, Revolution, Hole, Fillet, and Chamfer dimensions directly in 3D or click the floating translucent callout for exact input.
  * **Show Final Ghost Preview**: display a translucent ghost of the final body while editing earlier features in the history tree.
* **Assembly & Topology Ergonomics**
  * **Smart Mate Accelerators**: live hover mate-connector coordinate triads with `Shift`-to-Lock, 1-click **Fastened (Lock All)**, **Flip Z**, and **Rotate 90°** quick-mate controls, plus **Assembly Replicate** to auto-mate repeated hardware into matching holes and circular edges in one step.
  * Component degree-of-freedom status indicators in the Model Tree and **Interference Detection**.
  * **Rollback Bar** and missing-reference diagnostics with ghost visualization to inspect and recover from topology changes cleanly.
* **Parametrics & Model Tree Clarity**
  * **Collapsible `Variables` Drawer (`App::VarSet`) & `#name` Autocomplete**: create, inline-edit, and delete native document variables directly in the Model pane with live recompute, and type `#` in any expression box to autocomplete `#name = value (VarSet.name)`.
  * **Dynamic Parent/Child Reference Arrows**: hover any feature in the Model Tree to highlight upstream parents (blue) and downstream children (violet) with curved gutter arrows (toggleable via `Tree Settings`).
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
