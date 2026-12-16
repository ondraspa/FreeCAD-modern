<div align="center">
  <a href="https://freecad.org"><img src="src/Gui/Icons/freecad.svg" height="92" width="92" alt="FreeCAD-modern logo"></a>
  <h1>FreeCAD-modern</h1>
  <p><strong>A Modern Parametric CAD, Simulation, Interop &amp; Tensile Engineering Fork of FreeCAD</strong></p>
  <p>
    100% native <code>.FCStd</code> compatibility &bull; Compact ribbon ergonomics &bull; Integrated CalculiX FEM, OpenFOAM CFD &amp; Reverse Topology &bull; Live Blender Bridge &bull; Parametric Tensile &amp; Stretch Tent Engineering
  </p>
  <p>
    <a href="#workspace-and-modern-interface">Interface</a> &bull;
    <a href="#faster-2d-sketching-and-diagnostics">Sketcher</a> &bull;
    <a href="#direct-3d-modeling-safety-nets-and-sheet-metal">3D &amp; Sheet Metal</a> &bull;
    <a href="#assembly-parametrics-and-model-tree">Assembly &amp; Parametrics</a> &bull;
    <a href="#studio-visuals-and-2d-production-drawings">Studio &amp; Drawings</a> &bull;
    <a href="#integrated-simulation-fem-reverse-topology-and-cfd">FEM / TopOpt / CFD</a> &bull;
    <a href="#universal-interop-and-live-blender-bridge">Interop &amp; Blender</a> &bull;
    <a href="#tensile-membrane-and-freeform-stretch-tent-engineering">Tensile &amp; Stretch Tents</a> &bull;
    <a href="#how-to-build-and-run">Build &amp; Run</a>
  </p>
</div>

<p align="center">
  <img src="docs/images/part_capped_section.png" width="960" alt="FreeCAD-modern workspace with compact Command Ribbon and real-time hatched capped 3D section view">
  <br>
  <em>Compact dark &amp; light desktop Command Ribbon, real-time solid-capped 3D section cuts, floating viewport HUDs, and full native <code>.FCStd</code> compatibility.</em>
</p>

---

## End-to-End Engineering Workflow

`FreeCAD-modern` keeps your entire design-to-fabrication pipeline inside **one standard `.FCStd` document** — switching seamlessly between curated task tabs while leaving classic FreeCAD workbenches one click away under **`+ More ▾`**:

```mermaid
flowchart LR
    SK["1. 2D Sketch<br/>Shaded Contours · Gap Fix<br/>Floating Dimension Pills"]
    PT["2. 3D Parts & Sheet Metal<br/>Instant3D · Fillet Safety Net<br/>3D Tube · K-Factor Unfold"]
    AS["3. Assembly & Parametrics<br/>Smart Mates · Ctrl+Drag<br/>#Variables · Configurations"]
    DR["2D Production Drawings<br/>True 3D Isometric Dims<br/>BOM · Auto-Balloons · Pack"]
    SM["Simulation Suite<br/>CalculiX FEM · Reverse TopOpt<br/>OpenFOAM Closed & Open CFD"]
    TN["Tensile & Stretch Tents<br/>Parametric Smooth NURBS<br/>EU/CZ/ES Wind · CNC Nesting"]
    IN["Interop & Blender Live<br/>3MF · GLB · USDZ · DXF/SVG<br/>Two-Way SubD ↔ NURBS"]

    SK --> PT --> AS
    AS --> DR
    AS --> SM
    AS --> IN
    PT --> TN
    TN --> SM
    TN --> IN
```

| Curated Ribbon Tab | What Lives Here |
| --- | --- |
| **Features / Sketch / Reference** | Parametric solid modeling, Instant3D drag handles, Smart Extrude, 3D Sketch & Tube Sweep, Sheet Metal bending/unfolding, ISO Fasteners, Fillet/Chamfer Safety Net, Shaded Contours, Gap Diagnostics. |
| **Assembly** | Smart Mate Connector Triad (`Shift`-to-Lock), **Bolted Joint (Hole Series + VDI 2230)**, Width/Center Mate, Hardware Replicate, `Ctrl+Drag` duplicate, Interactive Exploded View scrubber, DOF indicators & Interference Detection. |
| **FEM / Fluids / Topology** | Guided CalculiX + Gmsh structural & assembly contact studies, Closed-cavity & Open wind-tunnel OpenFOAM CFD with 3D streamlines, and semantic Reverse Topology Optimization for compliant piezo mechanisms. |
| **Drawing** | View Layout palette, automatic **True 3D Isometric/Oblique dimensions**, deduplicated Hole Callouts (`4X Ø9.0 THRU`), BOM + Auto-Balloons on Magnetic Lines, and 1-click multi-format Export Pack. |
| **Tensile** | Live parametric **Smooth NURBS** membrane canopies (with hidden toggleable calculation mesh), FDM+DR form-finding, CalculiX `*NLGEOM` + OpenFOAM wind coupling, EU/CZ/ES wind/snow compliance, Modular Truss Stage Simulator, 1:1 CNC nesting, and **Freeform Stretch Tent Studio**. |
| **Evaluate & `+ More ▾`** | Live Capped 3D Section, Quick Measure HUD, Mass Properties & 3D CoM, Selection Filter (`Alt+F`), Appearances & Studio Lighting, Export Studio, Import Doctor, Live Blender Bridge, and access to all upstream FreeCAD workbenches. |

---

## Workspace and Modern Interface

Designed for clean 1280×800+ desktop viewports without losing access to any FreeCAD command. Switch between **Modern CAD** (Dark), **Modern CAD Light**, and **FreeCAD Classic** anytime in `Edit → Preferences → General → Preference Packs`.

<table>
  <tr>
    <td width="33.3%" valign="top">
      <img src="docs/images/ui_view_orientation_popover.png" width="100%" alt="Modern Dark theme with Shift+Space View Orientation Popover">
      <br><br>
      <strong>Compact Ribbon &amp; <code>Shift+Space</code> View Popover</strong><br>
      Context-aware ribbon tabs, Heads-Up View Bar, Confirmation Corner, and an instant 3×3 orientation grid (<code>Shift+Space</code>) with <em>Normal To</em>, <em>Fit All</em>, and <em>Section Cut</em> — keeping <code>Space</code> free for Hide/Show.
    </td>
    <td width="33.3%" valign="top">
      <img src="docs/images/ui_skey_cursor_palette.png" width="100%" alt="S-Key context cursor shortcut palette with live inline fuzzy command search">
      <br><br>
      <strong><code>S</code>-Key Cursor Palette &amp; Inline Fuzzy Search</strong><br>
      Tap <code>S</code> anywhere in the viewport to spawn a context-aware 3×5 icon palette (adapting to <em>Part, Sketch, Assembly, Drawing, FEM/CFD, and Tensile</em>) with an inline CAD-synonym search bar to launch any command in 2 keystrokes.
    </td>
    <td width="33.3%" valign="top">
      <img src="docs/images/ui_modern_light_theme.png" width="100%" alt="Modern Light theme with breadcrumbs and View Palette">
      <br><br>
      <strong>Modern CAD Light Pack &amp; Breadcrumbs</strong><br>
      Soft 3-point faded light studio canvas with crisp vector icons, clickable top-left entity breadcrumbs (<em>Body → Feature → Sketch → Face</em>), docked View Palette, and non-blocking viewport HUD overlays.
    </td>
  </tr>
</table>

> **Everyday Navigation Shortcuts**
> `Alt+C` / `Ctrl+K` Command Search (`⌕`) &bull; `Shift+Space` View Orientation Popover &bull; `Alt+F` Selection Filter (`X` Faces, `E` Edges, `V` Vertices, `B` Bodies) &bull; `Y` / `Shift+Y` Hover-Hide &amp; Restore &bull; `` ` `` or `G, G` Select Other (cycle hidden faces) &bull; `S` Context Shortcut Bar.

---

## Faster 2D Sketching and Diagnostics

<table>
  <tr>
    <td width="33.3%" valign="top">
      <img src="docs/images/sketch_shaded_contours.png" width="100%" alt="Shaded closed sketch contours and Trim to Construction">
      <br><br>
      <strong>Shaded Contours &amp; Multi-Contour Pads</strong><br>
      Closed sketch loops shade automatically (darker for nested regions) so you spot watertight profiles instantly and pick sub-regions from one master sketch to drive multiple Pads/Pockets. Includes <strong>Trim to Construction (<code>J</code>)</strong>, Power-Trim swipe trail, and sticky magnetic snap guides.
    </td>
    <td width="33.3%" valign="top">
      <img src="docs/images/sketch_floating_dimension.png" width="100%" alt="Translucent inline floating dimension pill">
      <br><br>
      <strong>Translucent Inline Dimension Pills</strong><br>
      Lightweight frameless editor pops right beside your geometry with icon-only actions (<code>✓</code>, <code>✕</code>, <code>R/Ø</code>, Reference, Name) instead of modal dialogs. Scoped single-key hotkeys: <code>L</code> Line, <code>C</code> Circle, <code>R</code> Rectangle, <code>Q</code> Construction, <code>T</code> Trim, <code>I</code> Coincident, <code>M</code> Symmetric, <code>D</code> Dimension.
    </td>
    <td width="33.3%" valign="top">
      <img src="docs/images/sketch_gap_diagnostics.png" width="100%" alt="Live open-endpoint and T-junction gap diagnostics">
      <br><br>
      <strong>Live Gap &amp; T-Junction Diagnostics</strong><br>
      Highlights open endpoints with amber rings and T-junctions with red diamonds, with a floating bar offering <strong>Zoom</strong> and 1-click <strong>Fix Gaps</strong>. Paired with 1-click <strong>Convert Entities</strong> (teal defining edges), <strong>Break Link</strong>, and live ghost Linear/Circular Sketch Patterns.
    </td>
  </tr>
</table>

---

## Direct 3D Modeling, Safety Nets and Sheet Metal

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/part_instant3d_handle.png" width="100%" alt="Instant3D direct drag handle and inline callout">
      <br><br>
      <strong>Instant3D Direct Drag Handles &amp; Show Final Ghost</strong><br>
      Click any Pad, Pocket, Revolution, Hole, Fillet, or Chamfer to grab a live 3D drag arrow and translucent inline callout directly in the viewport. Toggle <strong>Show Final</strong> to preview a translucent ghost of the finished body while editing earlier features.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/part_fillet_safety_net.png" width="100%" alt="Fillet max-radius safety net and inline recovery bar">
      <br><br>
      <strong>Fillet / Chamfer Safety Net &amp; Plain-Language Error Assistant</strong><br>
      When an edge radius fails, FreeCAD-modern highlights the exact failing edge in crimson, binary-searches the maximum valid radius, and offers 1-click <code>[Use Max mm]</code> or <code>[Drop Edge]</code>. Cryptic kernel errors translate into plain-language banners with guided fixes.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/part_sheet_metal_unfold.png" width="100%" alt="Parametric sheet metal bent flanges and 1:1 unfolded flat pattern">
      <br><br>
      <strong>Parametric Sheet Metal &amp; 1:1 DXF Unfolding</strong><br>
      Create base flanges and multi-edge bends with real material K-factors (Aluminum 5052, Mild/Stainless Steel, Copper) and unfold directly into a flat pattern with bend-line overlays and 1:1 laser/plasma DXF export.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/part_3dtube_fasteners.png" width="100%" alt="Smart Extrude, 3D Sketch Tube Sweep, ISO Fasteners and Bearings">
      <br><br>
      <strong>3D Sketch Tube Sweep, Direct Edit &amp; Hardware Library</strong><br>
      Build bent spaceframes with 3D polyline/fillet Tube Sweep, edit imported STEP solids with <em>Delete Face / Offset Face / Split Body</em>, and drop in parametric ISO fasteners (SHCS, hex bolts, nuts, washers), ball bearings, cosmetic threads, and surface decals.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/part_dfm_studio_dialog.png" width="100%" alt="DFM Manufacturability Studio scorecard, thresholds, and click-to-highlight face diagnostics">
      <br><br>
      <strong>DFM Manufacturability Studio (<code>Evaluate → DFM Check</code>)</strong><br>
      Evaluate exact OCCT <strong>Draft Angles</strong>, <strong>Mold Undercuts</strong>, hybrid <strong>Ray-Cast + Rolling-Ball Wall Thickness</strong>, and <strong>3D-Print Overhangs</strong> with traffic-light Molding / CNC / 3D-Print readiness scorecards, click-row-to-highlight face picking, and HTML report export.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/part_dfm_wall_thickness_3d.png" width="100%" alt="Live 3D wall thickness heatmap highlighting thin red fin, nominal teal walls, and amber thick boss">
      <br><br>
      <strong>Live Non-Destructive 3D DFM Overlays</strong><br>
      Instantly color-codes every face in the 3D viewport — crimson red thin ribs (<code>0.70 mm</code>), emerald teal nominal walls, and amber sink-mark bosses (<code>12.0 mm</code>) — with lossless 1-click color restore and instant mode switching.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/part_weldment_steel_cutlist.png" width="100%" alt="Structural Weldments builder generating SHS 40x40x3 workbench with 45-degree miters, gussets, baseplates, and stock-bar nesting cut-list">
      <br><br>
      <strong>Structural Weldments &amp; Saw Cut-List Nesting (<code>Reference → Weldments</code>)</strong><br>
      Generate steel frames (<code>SHS · RHS · IPE · UPN · Angle · Pipe</code>) from presets or any 2D/3D sketch with automatic <strong>45° bisector miters</strong>, flush T-junction butt trims, corner gussets, bolted floor baseplates, and <strong>6 m stock-bar FFD nesting</strong> (CSV &amp; printable SVG HTML).
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/part_weldment_tslot_4040.png" width="100%" alt="Modular T-Slot 4040 anodized aluminum robotics cube frame with real extruded channels and gussets">
      <br><br>
      <strong>Modular Extruded T-Slot Aluminum Frames (<code>2020 · 3030 · 4040 · 4080</code>)</strong><br>
      Extrude true multi-channel 6063-T6 aluminum T-slot profiles with central threaded bores, mitered or butt-trimmed corners, corner gusset brackets, and 3 m aluminum bar cut-lists for enclosures, robotics, and machine guarding.
    </td>
  </tr>
</table>

---

## Assembly, Parametrics and Model Tree

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/asm_smart_mate_triad.png" width="100%" alt="Smart Mate Connector Triad and Fastened mate">
      <br><br>
      <strong>Smart Mate Triad, Width Mate &amp; Replicate</strong><br>
      Hover any face, edge, or hole for an instant mate-connector coordinate triad (hold <code>Shift</code> to lock onto a face), apply 1-click <strong>Fastened</strong>, <strong>Flip Z</strong>, <strong>Rotate 90°</strong>, or symmetric <strong>Width / Center Mate</strong>, and use <strong>Replicate</strong> to populate matching bolts across an entire hole pattern at once.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/asm_explode_bar.png" width="100%" alt="Ctrl+Drag quick duplicate and interactive Exploded View scrubber">
      <br><br>
      <strong><code>Ctrl+Drag</code> Duplicate &amp; Exploded View Scrubber</strong><br>
      Hold <code>Ctrl</code> while dragging any component to clone a linked <code>App::Link</code> instance in one undoable move. Scrub Exploded Views smoothly from <code>0%–100%</code> with <strong>Play / Pause</strong>, <strong>Collapse</strong>, and 1-click <strong>Send to Drawing</strong>, plus DOF badges (<code>(f)</code> / <code>(-)</code>) and Interference Detection.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/asm_bolted_connection_wizard.png" width="100%" alt="Smart Bolted Connection and VDI 2230 Joint Studio dialog with counterbored cutaway flange and BOM table">
      <br><br>
      <strong>Smart Bolted Connection &amp; VDI 2230 Joint Studio (<code>Assembly / Reference → Bolted Joint</code>)</strong><br>
      Auto-sizes commercial ISO bolt lengths across multi-plate stacks and computes live <strong>VDI 2230 / ISO 898-1</strong> tightening torque (N·m), nominal &amp; residual clamp forces, thread engagement depth, and yield/separation/slip safety factors with CSV &amp; SVG+HTML engineering reports.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/asm_bolted_hole_series_cutaway.png" width="100%" alt="90-degree cutaway counterbored blind-tapped flange with cyan cosmetic threads alongside through-bolted hex-nut lap splice">
      <br><br>
      <strong>Multi-Part Hole-Series Machining (Counterbore, Blind Tap &amp; Through-Nut)</strong><br>
      Ray-casts through plate stacks to cut synchronized ISO 273 clearance bores, counterbores, 90° countersinks, and blind-tapped drill holes with Drawing callouts (<code>8X M8x1.25 6H</code>) + 3D bolt/washer/nut stacks — with a live <strong>90° Cutaway</strong> inspection slice.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/part_power_transmission_gears.png" width="100%" alt="Power Transmission Studio with helical gear pair, DIN 6885 keyways, ISO 6336 stress check, and BOM schedule">
      <br><br>
      <strong>Power Transmission Studio &amp; ISO 6336 Checks (<code>Assembly / Reference → Gears / Belt</code>)</strong><br>
      Generate parametric involute spur, quiet helical, and epicyclic planetary gear stages with DIN 6885-1 shaft keyways &amp; stepper D-flats, paired with live <strong>ISO 6336</strong> root-bending (<code>σ<sub>F</sub></code>, <code>SF</code>), flank-pitting (<code>σ<sub>H</sub></code>, <code>SH</code>), total contact-ratio (<code>ε<sub>γ</sub></code>), and torque checks plus CSV &amp; SVG+HTML engineering reports.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/part_timing_belt_and_planetary.png" width="100%" alt="3D epicyclic planetary gear stage alongside HTD 5M double-flanged timing pulleys and wrapped synchronous timing belt drive">
      <br><br>
      <strong>Epicyclic Planetary Stages &amp; Synchronous 3D Timing Belt Drives</strong><br>
      Build multi-planet epicyclic gearsets (<em>Sun + Planets + Translucent Internal Ring + Carrier</em>) with branch load sharing alongside double-flanged synchronous timing pulleys (<code>GT2 2M · HTD 5M · HTD 8M · T5</code>) and wrapped 3D timing belts with exact pitch-tooth center-distance solving and belt tension safety checks.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/param_variables_autocomplete.png" width="100%" alt="Collapsible Variables drawer and hash expression autocomplete">
      <br><br>
      <strong><code>Variables</code> Drawer (<code>App::VarSet</code>) &amp; <code>#name</code> Autocomplete</strong><br>
      Create and inline-edit native document variables right in the Model pane with instant recompute, and type <code>#</code> in any dimension or expression field to autocomplete <code>#name = value (VarSet.name)</code>. Paired with the visual <strong>Configurations</strong> drawer for 1-click design variants.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/param_tree_arrows.png" width="100%" alt="Dynamic parent and child reference arrows in the Model Tree">
      <br><br>
      <strong>Dynamic Parent/Child Tree Arrows &amp; Rollback Bar</strong><br>
      Hover any feature in the Model Tree to trace upstream parents (blue) and downstream children (violet) with curved gutter arrows. Includes an interactive <strong>Rollback Bar</strong> and missing-reference ghost repair diagnostics.
    </td>
  </tr>
</table>

---

## Studio Visuals and 2D Production Drawings

<table>
  <tr>
    <td width="33.3%" valign="top">
      <img src="docs/images/studio_appearances_lighting.png" width="100%" alt="Studio Appearances swatch panel, density sync, and Quick Measure HUD">
      <br><br>
      <strong>Material Swatches &amp; Studio Lighting</strong><br>
      Apply 12 calibrated engineering finishes (anodized aluminum, brass, stainless, acrylic, rubber) that sync real density into <strong>Mass Properties</strong> and the bottom <strong>Quick Measure HUD</strong>, plus a per-face <strong>Face Brush</strong> and <em>Studio / Technical / Draft</em> lighting presets.
    </td>
    <td width="33.3%" valign="top">
      <img src="docs/images/drawing_balloons_bom_export.png" width="100%" alt="2D drawing with BOM, Magnetic Line Auto-Balloons, Smart Hole Callout, and Export Pack">
      <br><br>
      <strong>Smart Hole Callouts, Auto-Balloons &amp; Export Pack</strong><br>
      Automatically counts matching patterned holes (<code>4X Ø9.0 THRU</code>), aligns BOM-linked <strong>Auto-Balloons</strong> along Magnetic Lines, and exports <strong>PDF + DXF + STEP + STL + BOM CSV</strong> into one folder in a single click.
    </td>
    <td width="33.3%" valign="top">
      <img src="docs/images/drawing_isometric_true3d_dims.png" width="100%" alt="True 3D dimensions on Isometric view matching Top orthographic view">
      <br><br>
      <strong>Automatic True 3D Isometric Dimensions</strong><br>
      Dimensions placed on Isometric, Dimetric, Trimetric, or oblique views automatically measure true 3D edge lengths, circular hole diameters (<code>⌀20</code>), and true angles (<code>90°</code>) instead of foreshortened paper projections — with a <code>True 3D</code> toggle in the dimension palette.
    </td>
  </tr>
</table>

---

## Integrated Simulation: FEM, Reverse Topology and CFD

Guided, one-workspace simulation workflows powered by open-source **CalculiX**, **Gmsh**, and **OpenFOAM** — with automated contact detection, cavity/wind-tunnel extraction, live readiness checklists, viewport results HUDs, and HTML reports.

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/sim_fem_study_hud.png" width="100%" alt="Modern FEM Study Inspector with CalculiX stress results and floating Results HUD">
      <br><br>
      <strong>Modern Structural &amp; Assembly FEM</strong><br>
      Guided <em>Setup Readiness</em> checklist, 1-click multi-body <strong>Auto Assembly Contacts</strong>, coarse-to-fine Gmsh slider, CalculiX solver runner, and floating <strong>Results HUD</strong> with Von Mises stress, Safety Factor (FoS), deformed animation, Max Probe, and HTML export.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/sim_reverse_topology.png" width="100%" alt="Reverse Topology Optimization synthesizing a compliant piezo amplifier flexure">
      <br><br>
      <strong>Reverse Topology Optimization (Compliant Mechanisms)</strong><br>
      Load any assembly, tag parts/faces semantically — <strong>Piezo Actuator</strong>, <strong>Locked Face</strong>, <strong>Preload Spring</strong>, <strong>Multiplier Domain</strong>, and <strong>Stylus Output Tip</strong> — auto-detect interfaces, maximize output stroke amplification, and export a smooth 2.5D/3D CAD solid ready for Wire-EDM or CNC.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/sim_cfd_closed_pipe.png" width="100%" alt="Closed internal flow CFD pipe with OpenFOAM velocity streamlines">
      <br><br>
      <strong>Closed Internal Flow CFD (Pipes, Manifolds, Valves)</strong><br>
      Select inlet/outlet openings to generate watertight <strong>Fluid Lids</strong> and extract the internal fluid cavity automatically, pick a calibrated fluid (Water, Air, Oil), solve turbulent <em>k-ω SST</em> in OpenFOAM, and inspect pressure drop (ΔP), volume flow rate, cut-planes, and 3D streamlines.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/sim_cfd_open_wind_tunnel.png" width="100%" alt="Open external flow CFD automated wind tunnel around aerodynamic body">
      <br><br>
      <strong>Open External Flow CFD (Automated Wind Tunnel)</strong><br>
      Wrap any solid or assembly in an automated aerodynamic wind-tunnel domain (with optional ground plane &amp; half-symmetry), solve in OpenFOAM, and read out drag force (F<sub>d</sub>, C<sub>d</sub>), lift force (F<sub>l</sub>, C<sub>l</sub>), mid-plane velocity contours, and 3D wake streamlines.
    </td>
  </tr>
</table>

---

## Universal Interop and Live Blender Bridge

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/interop_export_studio.png" width="100%" alt="Universal Export Studio for 3MF, glTF/GLB, USDZ, DXF/SVG, and Release Packs">
      <br><br>
      <strong>Universal Export Studio &amp; Smart Import Doctor</strong><br>
      Export multi-color <strong>3MF</strong> (with direct slicer handoff), exact-normal PBR <strong>glTF / GLB</strong>, Apple/Blender <strong>USDZ</strong>, 1:1 layered laser/CNC <strong>DXF &amp; SVG</strong>, or a zipped multi-format <strong>Release Pack</strong>. The paired <strong>Import Doctor</strong> repairs STEP/IGES gaps, scales units, and converts STL/OBJ meshes into clean parametric B-Rep solids.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/interop_blender_live_bridge.png" width="100%" alt="Live Two-Way Blender to FreeCAD Bridge server and add-on installer">
      <br><br>
      <strong>Live Two-Way Blender ↔ FreeCAD Bridge</strong><br>
      Built-in local bridge server + 1-click Blender 4.2+ add-on installer. Streams exact OCCT split normals, Z-up meters, PBR materials, and collections to Blender in <code>&lt; 300 ms</code> while preserving Blender shaders/modifiers via persistent UUIDs — and pulls Blender quad SubD cages straight back into stitched OCCT NURBS solids.
    </td>
  </tr>
</table>

---

## Tensile Membrane and Freeform Stretch Tent Engineering

A complete architectural fabric, temporary event structure, and freeform stretch tent workbench (`Mod/Tensile`) built natively on FreeCAD's OCCT kernel, CalculiX `*NLGEOM`, and OpenFOAM:

```mermaid
flowchart LR
    P1["Parametric Form<br/>Smooth Analytical NURBS<br/>Hidden Calc Mesh · VarSet"]
    P2["Equilibrium Form-Finding<br/>Hybrid FDM + Nonlinear DR<br/>Elastomeric Mushroom-Dome"]
    P3["Normative Loads & FEA<br/>EU / CZ / ES Wind & Snow<br/>CalculiX *NLGEOM + Wind CFD"]
    P4["Rigging & Fabrication<br/>Truss Stage Sim · Stretch Kits<br/>1:1 CNC Nesting · Norm Report"]

    P1 --> P2 --> P3 --> P4
```

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_parametric_nurbs.png" width="100%" alt="Parametric smooth NURBS tensile membrane with calculation mesh hidden">
      <br><br>
      <strong>Parametric Smooth NURBS Canopy (Hidden Calculation Mesh)</strong><br>
      Every architectural tent (Hypar, Star Sail, Conic, Ridge-Valley, Arch Vault, ETFE Cushion, Bending-Active Dome, Custom 3D Wire, and Stretch Tents) renders as a clean, facet-free analytical <strong>B-Spline NURBS surface</strong> while keeping the underlying FEA/form-finding calculation triangle mesh <strong>hidden by default</strong>.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_calculation_mesh.png" width="100%" alt="Live parametric tent resize with calculation mesh toggled visible">
      <br><br>
      <strong>Live Parametric Re-Solve &amp; 1-Click Mesh Overlay</strong><br>
      Edit <code>SpanX</code>, <code>SpanY</code>, <code>HighPointZ</code>, <code>LowPointZ</code>, <code>CableSagPct</code>, <code>Prestress</code>, or <code>MeshResolution</code> in the Inspector, Data tab, or via <code>#VarSet</code> expressions to automatically re-solve FDM+DR equilibrium and update masts, cables &amp; anchors — toggling <strong>Show Calc Mesh</strong> whenever you want to inspect the underlying FEA mesh.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_wind_calc_normatives.png" width="100%" alt="Country Wind and Snow Load Calculator for EU, Czech Republic, and Spain">
      <br><br>
      <strong>Country Wind &amp; Snow Calculator (EU / CZ / ES) + Normative Report</strong><br>
      Choose <strong>EU (EN 1991-1-4)</strong>, <strong>Czech Republic (ČSN EN NA)</strong>, or <strong>Spain (CTE DB-SE-AE)</strong> with city presets to compute peak velocity pressure, ULS uplift/snow combinations, and required anchor ballast — then apply directly to CalculiX `*NLGEOM` FEA and generate an automated HTML/PDF/JSON Compliance Dossier.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_truss_stage_sim.png" width="100%" alt="Interactive Modular Truss Stage Simulator and 21-part rigging catalog">
      <br><br>
      <strong>Modular Truss Stage Simulator &amp; 21-Part Rigging Library</strong><br>
      Configure multi-bay F34/F33 aluminum box truss stages with corner cubes, baseplates, 1000 kg concrete ballast blocks, turnbuckles, shackles, and draped tensioned canopy roofs — auto-generating complete 3D CAD assemblies, rigging BOMs, and total system weight.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_cnc_roll_nesting.png" width="100%" alt="Geodesic cutting patterns and 1:1 CNC fabric roll nesting preview">
      <br><br>
      <strong>Geodesic Cutting Patterns &amp; 1:1 CNC Plotter Export</strong><br>
      Slice geodesic, planar, or radial seams, flatten doubly-curved panels with LSCM/ARAP isometry, apply biaxial warp/weft fabric compensation, add weld allowances, cable pockets, alignment V-notches &amp; corner patches, preview roll waste, and export layered 1:1 <strong>DXF + SVG + Hardware Cut List CSV</strong>.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_stretch_tent_studio.png" width="100%" alt="Freeform Stretch Tent Design Workspace with 2D pole planner and knitted stretch form-finding">
      <br><br>
      <strong>Freeform Stretch Tent Design Studio</strong><br>
      Interactive 2D King (250 mm mushroom) &amp; Queen (150 mm dome) push-up pole planner, <strong>semi-elastic 4-way &amp; 2-way knitted fabric</strong> J-curve physics (~18–22% soft shaping into 15–25× stiff knit lock-up), 3-stage rigging sequence (<em>Staked → Poles Up → Ratchet Locked</em>), modular aluminum/timber pole decomposition, perimeter styles, twin gutters &amp; rigging BOM.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_stretch_pole_slip.png" width="100%" alt="Too-close center poles triggering 5 m spacing warning, low fabric overflow, and inward pole slip vectors">
      <br><br>
      <strong>Knitted Lock-Up Map, 360° Pole Overflow &amp; Slip Vectors</strong><br>
      Enforces field rigging spacing (&ge;&nbsp;5.0&nbsp;m between poles &amp; outer borders, ~3.5&nbsp;m @ 5&nbsp;m edge &rarr; 5.0&nbsp;m @ 7.5&nbsp;m), detects low-overflow mushroom caps that slide/lean into each other with 2D/3D slip arrows, checks nonlinear wind-gust pole unload, and runs coupled priority-flood rainwater ponding FSI.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_stretch_rough_terrain.png" width="100%" alt="15x20m stretch tent rigged on sloped rough undulating terrain with 3D trees, retaining wall, and boulders">
      <br><br>
      <strong>Non-Flat Sloped Terrain, Trees, Walls &amp; Obstacles</strong><br>
      Rig stretch tents on sloped hillsides, terraced patios, or undulating rough ground with 3D terrain-following pole baseplates and ground pegs, unilateral canopy draping over retaining walls &amp; boulders, and automated tree trunk/branch clearance checks.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_stretch_sun_shade_sim.png" width="100%" alt="Stretch tent 5. Sun & Crew workspace showing hourly guest floor shade table, sun azimuth vector, and Crew Field Sheet export">
      <br><br>
      <strong>Sun-Path Shade Schedule &amp; Crew Field Rigging Sheet</strong><br>
      Astronomical sun-path calculator with 9 European site presets (Madrid, Barcelona, Marbella, Ibiza, Prague, Brno, Vienna, Lisbon, London), compass rotation, live 09:00–19:00 guest-floor shade coverage table, one-click sun-facing side drop, and printable self-contained HTML + SVG field crew stakeout &amp; modular pole-stack assembly sheets.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_stretch_3d_sun_shadow.png" width="100%" alt="3D sloped terrain with stretch tent, golden sun ray vector, and projected ground shadow at 19:30">
      <br><br>
      <strong>Real-Time 3D Sloped-Terrain Shade Projection</strong><br>
      Ray-casts the knitted 3D canopy onto flat or sloped undulating terrain in real time as you scrub the solar hour slider, rendering the 3D sun beacon, incoming ray vector, and crisp ground shadow polygon alongside surrounding trees and walls for accurate ceremony and dining shade planning.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_stretch_topview_patches_vbridle.png" width="100%" alt="Stretch tent workspace showing 500 mm perimeter patches, 3-leg V-bridle window guys, perpendicular side guys, 45 deg and dual-orthogonal corner guys, 1.5 m soldier poles, and 6000 daN storm belts">
      <br><br>
      <strong>500 mm Perimeter Patches, Window V-Bridles &amp; Soldier Poles</strong><br>
      Models 500 mm 3-layer perimeter webbing patches, 11°-leaning outer side poles with rubber feet and apex pins/shackles, 3-leg &Oslash;10 mm Window V-Bridles + O-rings pulling perpendicularly (90&deg;) to each side, 45&deg; low corners or dual orthogonal raised corner guys, 1.5 m-inset &Oslash;50&times;1.6 wall soldier poles on closed sides, and over-canopy 6000 daN safety storm belts.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_en13782_tentbook_blueprint.png" width="100%" alt="Automated EN 13782 Tentbook multi-view blueprint with Top View, Front/Side Elevations, hardware specification block, and plot dimensions">
      <br><br>
      <strong>EN 13782 Structural Tentbook &amp; Multi-View Blueprint</strong><br>
      Generates complete EN 13782 verification dossiers (HTML + vector SVG + PDF + JSON) with Top/Front/Side elevations, 5-terrain-category evacuation wind table, C<sub>p</sub> = &minus;0.70 / &minus;1.30 combinations, 10 Eurocode Alu/Wood/Membrane/Guy Unity Checks, EN 13782 Table 5 stake &amp; ballast matrices, and 3D node reaction schedules.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_freeform_f600_multipole.png" width="100%" alt="Freeform F-600 12-pole festival stretch tent workspace with unlimited center-pole Auto Grid, click-and-drag 2D plan, 3D Kit controls, and authentic Freeform SKU rigging BOM">
      <br><br>
      <strong>Unlimited Center Poles &amp; Next-Gen Freeform&reg; Flagships</strong><br>
      Place unlimited internal King &amp; Queen push-up poles via continuous click-to-drop, direct 2D drag-and-drop, or the 1-click <code>Cols &times; Rows</code> Auto Grid generator (<code>Grid</code>, <code>Ridge+Queens</code>, <code>Staggered</code>) on tents up to 60&times;60 m, alongside official <strong>Octa-380</strong>, <strong>F-600</strong> (12 poles), and <strong>F-1000</strong> (16 poles) festival presets with complete Freeform&reg; SKU BOMs.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_freeform_rigging_closeup.png" width="100%" alt="3D closeup of 12-pole custom Freeform stretch tent showing protruding outer poles, PVC caps, apex pins, bow shackles, 3-leg Window V-Bridles, V-Peg twin-stake webbing straps, Swivel Base Plates, Framed Clear PVC V3 Sidewalls, J-Pegs, Timber Deck, and 1.78 m scale figure">
      <br><br>
      <strong>Full 3D Freeform&reg; Rigging Hardware Directly on the Tent</strong><br>
      Renders every authentic Freeform&reg; component in 3D: +160 mm protruding outer poles with Black PVC caps (<code>4AR00015</code>), horizontal Apex Pins (<code>4FS00007</code>) &amp; dual Bow Shackles (<code>4FS00155</code>), signature V-Shaped Twin-Peg Webbing Straps (<code>4FS00043</code>) with angled Y25 stakes &amp; Peg Covers (<code>PEGC0001</code>), Universal Slider (<code>4FS00250</code>), Swivel (<code>4FS00265</code>) &amp; 4-Peg Anchor Base Plates (<code>4FS00260</code>), Framed Clear PVC V3 Sidewalls + J-Pegs (<code>4FS00225</code>), curved half-pipe Joining Gutter V3, Pole Socks, Ground Sheet/Timber Deck, and a 1.78 m rigger scale figure.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_vbridle_720gsm_comparison.png" width="100%" alt="Side-by-side 3D comparison of Freeform F3 Pro 720 g/m2 stretch tent border hanging down 274 mm without V-Bridles vs stretched taut to 29 mm with 3-Leg Window V-Bridles 4FS00020">
      <br><br>
      <strong>Freeform&reg; F3 Pro 720 g/m&sup2; Fabric Weight &amp; V-Bridle Border Physics</strong><br>
      Couples the real <strong>720 g/m&sup2;</strong> canopy self-weight (editable 450&ndash;1100 g/m&sup2;) plus the 3-ply reinforced border hem dead-load directly into the 3D Dynamic Relaxation equilibrium. Without outer 3-Leg Window V-Bridles (<code>4FS00020</code>), the heavy border visibly hangs down (~274 mm) between poles; engaging the flanking V-bridle legs stretches the border taut (~29 mm, &minus;89% droop) and cuts 80 km/h wind-gust flutter by 3&times;.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_f3pro_720gsm_workspace.png" width="100%" alt="Stretch tent workspace showing live 720 g/m2 fabric weight KPI, border droop readout, V-Bridles toggle, and [F3PRO_720] canopy mass in the Freeform rigging BOM">
      <br><br>
      <strong>Live Fabric Mass BOM, Border Droop KPI &amp; EN 13782 Dead-Load</strong><br>
      Displays real-time fabric weight (<code>720 g/m&sup2;</code>, canopy + 3-ply hem mass in kg &amp; kN), live border eave droop status (<em>V-Bridle Taut</em> vs <em>Hanging Warning</em>), an explicit <code>[F3PRO_720]</code> canopy row in the Rigging BOM without mass double-counting, and transfers the true fabric self-weight into pole axial loads, peg pull-out checks, and the EN 13782 Tentbook <code>CO1</code> load combination.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_border_insets_workspace.png" width="100%" alt="Freeform stretch tent workspace showing scalloped border insets with little arches between outer poles, golden internal border rope in the 2D plan, and live Inset % and Rope kN controls">
      <br><br>
      <strong>Border Insets (Little Arches Between Outer Poles) &amp; Tensionable Internal Rope</strong><br>
      Switch any stretch tent from straight modular V-bridles to the <strong>Inset Arches + Border Rope</strong> version with live <strong>Inset %</strong> (0&ndash;15%) and <strong>Rope Tension (kN)</strong> (0.4&ndash;6.0 kN) controls. Carves scalloped catenary cutouts into the flat reference pattern, updates the golden scalloped border in the 2D plan, and logs <code>[BORDER_ROPE_12MM]</code> length &amp; mass in the Rigging BOM.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_border_insets_closeup.png" width="100%" alt="3D eye-level closeup of 12x15 m stretch tent showing crisp upward little arches between every pair of outer poles and the continuous braided internal border tension rope">
      <br><br>
      <strong>3D Arched Eaves, Internal Hem Rope &amp; Tension-Coupled Equilibrium</strong><br>
      Each bay between outer poles sweeps gracefully upward into a taut architectural arch (+353 mm rise at 9% inset / 3.0 kN rope) traced by the visible braided &Oslash;12 mm internal border rope and stainless apex exit cleats&mdash;tightening the internal rope pulls the 720 g/m&sup2; border razor-taut (15 mm sag) and transfers real chord tension into the outer guy anchors.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_live_rigging_dragger_workspace.png" width="100%" alt="Non-modal Stretch Tent Studio alongside the 3D viewport showing interactive 2D/3D pole height handles, perimeter patch relocation, shared ground-anchor snap ring, and Live Solver controls">
      <br><br>
      <strong>Interactive 2D &amp; 3D Rigging Dragging &amp; Shared-Anchor Snapping</strong><br>
      Open the non-modal <strong>Stretch Tent Workspace</strong> alongside the 3D viewport and directly drag any rigging part: lengthen or shorten internal King/Queen poles, pull low corners up into raised corner poles (<code>corner_sw</code>), slide outer perimeter poles between 500 mm webbing patches, tilt pole feet to adjust rake, or drag guy-line anchors across terrain with automatic 0.45 m magnetic snapping onto shared ground pegs or site bollards.
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/tensile_live_rigging_handles_3d.png" width="100%" alt="3D viewport close-up of color-coded rigging drag handles (blue/amber height cones, teal webbing patch cubes, orange rake spheres, emerald ground pegs with cyan snap ring) and floating live DR HUD callout">
      <br><br>
      <strong>Warm-Started Real-Time Live Shape Solver &amp; 3D Viewport HUD</strong><br>
      Dragging any 2D plan element or Coin3D viewport handle triggers a warm-started 28-iteration knitted Dynamic Relaxation pass (~65 ms) with &lt;1 ms shaded canopy and hardware preview updates plus a floating live HUD readout, before committing the full 340-iteration Smooth NURBS canopy and OCCT hardware assembly into a single undo transaction on release.
    </td>
  </tr>
</table>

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
[Documentation](https://freecad.org/docs/) •
[Forum](https://forum.freecad.org/) •
[Upstream Git repository](https://github.com/FreeCAD/FreeCAD) •
[Developers Handbook](https://www.freecad.org/dev) •
[Blog](https://www.freecad.org/news/)

### Contributing

Read the [contribution process](CONTRIBUTING.md) and the [contributor guidelines](contrib/guidelines/README.md) before submitting changes.

---

<p>Upstream FreeCAD receives generous infrastructure support from
  <a href="https://www.kipro-pcb.com/">KiCad Services Corp.</a>
</p>
