# SPDX-License-Identifier: LGPL-2.1-or-later

"""Interactive Qt GUI dialogs for Country Wind/Snow Calculator (EU/CZ/ES), Web-Style Tent Rigging Simulator, and Normative Compliance Report."""

from __future__ import annotations

import json
import os
from typing import Optional

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

from tensile_core.cad_builder import (
    create_or_update_tensile_study,
    get_active_tensile_study,
    load_mesh_from_study,
)
from tensile_core.compliance_report import (
    ComplianceReportResult,
    evaluate_normative_compliance,
    generate_normative_compliance_report,
)
from tensile_core.form_finding import solve_form_finding
from tensile_core.materials import get_membrane_material
from tensile_core.presets import generate_preset
from tensile_core.rigging_library import (
    RIGGING_CATALOG,
    RiggingAssemblyResult,
    RiggingBOMItem,
    auto_rig_tent_assembly,
    build_rigging_part_shape,
    build_truss_stage_frame,
    list_rigging_parts,
)
from tensile_core.tensile_fea import run_tensile_fea_for_study
from tensile_core.wind_normatives import (
    CITY_PRESETS,
    COUNTRY_METADATA,
    SNOW_ZONES,
    WIND_ZONES,
    WindSnowCalcInput,
    WindSnowCalcResult,
    build_normative_triangle_pressures_pa,
    calculate_tent_wind_snow_loads,
)

from .progress_dialog import run_with_tensile_progress
from .ui_panels import refresh_tensile_inspector_if_open


def _groupbox_qss(obj_name: str) -> str:
    return f"""
        #{obj_name} QGroupBox {{
            margin-top: 16px;
            padding: 8px;
        }}
        #{obj_name} QGroupBox::title {{
            subcontrol-origin: margin;
            subcontrol-position: top left;
            left: 6px;
            top: 0px;
            padding: 0 3px;
        }}
    """


def _ensure_active_study_and_mesh():
    """Return `(doc, study, mesh)`, auto-creating a quick Hypar tent if none is open yet."""
    doc = FreeCAD.ActiveDocument
    if doc is None:
        doc = FreeCAD.newDocument("TensileProject")
    study = get_active_tensile_study(doc)
    mesh = load_mesh_from_study(study) if study is not None else None
    if mesh is None:
        raw = generate_preset("hypar", span_x_m=8.0, span_y_m=8.0, high_z_m=4.2, low_z_m=2.4)
        ff = solve_form_finding(raw)
        study = create_or_update_tensile_study(doc, ff.mesh, ff_result=ff, study_name="TensileStudy")
        mesh = ff.mesh
        if FreeCAD.GuiUp and FreeCADGui.ActiveDocument and FreeCADGui.ActiveDocument.ActiveView:
            FreeCADGui.ActiveDocument.ActiveView.viewIsometric()
            FreeCADGui.ActiveDocument.ActiveView.fitAll()
    return doc, study, mesh


def _save_wind_input_on_study(study, inp: WindSnowCalcInput, res: WindSnowCalcResult) -> None:
    if study is None:
        return
    if not hasattr(study, "WindNormativeJSON"):
        study.addProperty("App::PropertyString", "WindNormativeJSON", "Tensile", "Country wind/snow normative state")
    payload = {
        "input": {
            "country": inp.country,
            "wind_zone": inp.wind_zone,
            "snow_zone": inp.snow_zone,
            "terrain_category": inp.terrain_category,
            "altitude_m": inp.altitude_m,
            "structure_use": inp.structure_use,
            "enclosed_sidewalls": inp.enclosed_sidewalls,
            "summer_only_no_snow": inp.summer_only_no_snow,
        },
        "result": res.to_dict(),
    }
    study.WindNormativeJSON = json.dumps(payload)


def _load_wind_input_from_study(study) -> WindSnowCalcInput:
    if study is not None and hasattr(study, "WindNormativeJSON") and study.WindNormativeJSON:
        try:
            d = json.loads(study.WindNormativeJSON).get("input", {})
            return WindSnowCalcInput(
                country=str(d.get("country", "EU")),
                wind_zone=str(d.get("wind_zone", "EU_26")),
                snow_zone=str(d.get("snow_zone", "EU_S2")),
                terrain_category=str(d.get("terrain_category", "II")),
                altitude_m=float(d.get("altitude_m", 200.0)),
                structure_use=str(d.get("structure_use", "temporary_en13782")),
                enclosed_sidewalls=bool(d.get("enclosed_sidewalls", False)),
                summer_only_no_snow=bool(d.get("summer_only_no_snow", False)),
            )
        except Exception:
            pass
    return WindSnowCalcInput(country="ES", wind_zone="ES_A", snow_zone="ES_Z4", terrain_category="III", altitude_m=650.0)


def _load_rigging_from_study(study) -> Optional[RiggingAssemblyResult]:
    if study is None or not hasattr(study, "RiggingPlanJSON") or not study.RiggingPlanJSON:
        return None
    try:
        d = json.loads(study.RiggingPlanJSON)
        bom = [
            RiggingBOMItem(
                part_id=b["part_id"],
                name=b["name"],
                category=b["category"],
                standard=b["standard"],
                quantity=int(b["quantity"]),
                unit_length_m=float(b.get("unit_length_m", 0.0)),
                total_mass_kg=float(b["total_mass_kg"]),
                unit_wll_kn=float(b["unit_wll_kn"]),
                ballast_mass_kg=float(b.get("ballast_mass_kg", 0.0)),
            )
            for b in d.get("bom", [])
        ]
        return RiggingAssemblyResult(
            group_name=d["group_name"],
            mast_part_id=d["mast_part_id"],
            head_part_id=d["head_part_id"],
            tensioner_part_id=d["tensioner_part_id"],
            shackle_part_id=d["shackle_part_id"],
            foundation_part_id=d["foundation_part_id"],
            objects_created=int(d["objects_created"]),
            anchor_count=int(d["anchor_count"]),
            foundation_units_per_anchor=int(d["foundation_units_per_anchor"]),
            total_hardware_mass_kg=float(d["total_hardware_mass_kg"]),
            total_ballast_mass_kg=float(d["total_ballast_mass_kg"]),
            total_system_mass_kg=float(d["total_system_mass_kg"]),
            provided_anchor_capacity_kn=float(d["provided_anchor_capacity_kn"]),
            required_anchor_uplift_kn=float(d["required_anchor_uplift_kn"]),
            ballast_ok=bool(d["ballast_ok"]),
            bom=bom,
        )
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 1. Easy Country Wind & Snow Load Calculator Dialog (EU / CZ / ES)
# ---------------------------------------------------------------------------
class WindSnowCalculatorDialog(QtWidgets.QDialog):
    """Easy interactive Wind & Snow Load Calculator for EU, CZ (ČSN EN), and ES (CTE DB-SE-AE)."""

    def __init__(self, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("TensileWindCalcDialog")
        self.setWindowTitle("Tent Wind & Snow Load Calculator (EU / CZ / ES)")
        self.setMinimumSize(640, 645)
        self.setStyleSheet(_groupbox_qss("TensileWindCalcDialog"))
        self._doc, self._study, self._mesh = _ensure_active_study_and_mesh()
        self._last_result: Optional[WindSnowCalcResult] = None
        self._updating = False
        self._build_ui()
        self._load_initial()

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(6)
        layout.setContentsMargins(10, 8, 10, 8)

        hdr = QtWidgets.QLabel(
            "<b>Easy Normative Wind &amp; Snow Load Calculator (EU / CZ / ES)</b><br>"
            "<span style='color:#94a3b8'>Select Country &amp; City/Zone to compute EN 1991-1-4 / ČSN EN / Spain CTE DB-SE-AE "
            "wind pressures, uplift, base shear &amp; required anchor ballast — then apply straight to CalculiX FEA.</span>"
        )
        hdr.setWordWrap(True)
        layout.addWidget(hdr)

        # Country & Site Selection
        site_box = QtWidgets.QGroupBox("1. Country Normative && Site Location")
        sf = QtWidgets.QFormLayout(site_box)
        sf.setVerticalSpacing(5)

        self.country_combo = QtWidgets.QComboBox()
        for cid in ("EU", "CZ", "ES"):
            self.country_combo.addItem(f"{cid} — {COUNTRY_METADATA[cid]['name']}", cid)
        self.country_combo.currentIndexChanged.connect(self._on_country_changed)
        sf.addRow("Country / Code:", self.country_combo)

        self.city_combo = QtWidgets.QComboBox()
        self.city_combo.currentIndexChanged.connect(self._on_city_selected)
        sf.addRow("Quick City Preset:", self.city_combo)

        self.wind_zone_combo = QtWidgets.QComboBox()
        self.wind_zone_combo.currentIndexChanged.connect(self._recalculate)
        sf.addRow("Wind Zone:", self.wind_zone_combo)

        self.snow_zone_combo = QtWidgets.QComboBox()
        self.snow_zone_combo.currentIndexChanged.connect(self._recalculate)
        sf.addRow("Snow Zone:", self.snow_zone_combo)

        row_ta = QtWidgets.QHBoxLayout()
        self.terrain_combo = QtWidgets.QComboBox()
        self.terrain_combo.addItem("Cat 0 — Open Sea / Exposed Coast", "0")
        self.terrain_combo.addItem("Cat I — Flat Coast / Lakes (ES Grado I)", "I")
        self.terrain_combo.addItem("Cat II — Open Countryside / Field (ES Grado II)", "II")
        self.terrain_combo.addItem("Cat III — Suburban / Town (ES Grado III–IV)", "III")
        self.terrain_combo.addItem("Cat IV — Dense Urban Center (ES Grado V)", "IV")
        self.terrain_combo.currentIndexChanged.connect(self._recalculate)
        self.alt_spin = QtWidgets.QDoubleSpinBox()
        self.alt_spin.setRange(0.0, 3000.0)
        self.alt_spin.setValue(250.0)
        self.alt_spin.setSuffix(" m a.s.l.")
        self.alt_spin.valueChanged.connect(self._recalculate)
        row_ta.addWidget(self.terrain_combo, 2)
        row_ta.addWidget(self.alt_spin, 1)
        sf.addRow("Terrain / Altitude:", row_ta)

        self.use_combo = QtWidgets.QComboBox()
        self.use_combo.addItem("Temporary Event Tent / Stage Canopy (EN 13782)", "temporary_en13782")
        self.use_combo.addItem("Permanent Architectural Membrane Structure (50-yr)", "permanent")
        self.use_combo.currentIndexChanged.connect(self._recalculate)
        sf.addRow("Structure Class:", self.use_combo)

        chk_row = QtWidgets.QHBoxLayout()
        self.sidewalls_chk = QtWidgets.QCheckBox("Enclosed Sidewalls (adds internal pressure Cpi)")
        self.sidewalls_chk.toggled.connect(self._recalculate)
        self.summer_chk = QtWidgets.QCheckBox("Summer / Snow-Free Operation")
        self.summer_chk.toggled.connect(self._recalculate)
        chk_row.addWidget(self.sidewalls_chk)
        chk_row.addWidget(self.summer_chk)
        sf.addRow("Options:", chk_row)
        layout.addWidget(site_box)

        # Live Calculation Readout
        res_box = QtWidgets.QGroupBox("2. Live Wind, Snow && Ballast Results")
        rl = QtWidgets.QVBoxLayout(res_box)
        rl.setSpacing(6)
        self.kpi_lbl = QtWidgets.QLabel()
        self.kpi_lbl.setWordWrap(True)
        self.kpi_lbl.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.MinimumExpanding)
        self.kpi_lbl.setMinimumHeight(104)
        self.kpi_lbl.setStyleSheet("background:#0f172a;color:#f8fafc;padding:8px 10px;border-radius:6px;font-size:11.5px;")
        rl.addWidget(self.kpi_lbl)

        self.combo_table = QtWidgets.QTableWidget(0, 4)
        self.combo_table.setHorizontalHeaderLabels(["Combination", "Formula", "Net Pressure", "Governing Mode"])
        self.combo_table.horizontalHeader().setStretchLastSection(True)
        self.combo_table.verticalHeader().setVisible(False)
        self.combo_table.setMinimumHeight(130)
        self.combo_table.setMaximumHeight(150)
        self.combo_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        rl.addWidget(self.combo_table)
        layout.addWidget(res_box)

        # Action Bar
        act_row = QtWidgets.QHBoxLayout()
        self.btn_calc_verbose = QtWidgets.QPushButton("Calculate (Verbose Log)")
        self.btn_calc_verbose.setStyleSheet("font-weight:bold;")
        self.btn_calc_verbose.setToolTip("Run step-by-step wind & snow calculation with live verbose progress monitor")
        self.btn_calc_verbose.clicked.connect(self._recalculate_verbose)
        self.btn_fea = QtWidgets.QPushButton("Apply && Run CalculiX *NLGEOM FEA")
        self.btn_fea.clicked.connect(self._apply_and_run_fea)
        self.btn_rig = QtWidgets.QPushButton("Open Rigging Builder...")
        self.btn_rig.clicked.connect(self._open_rigging)
        self.btn_rep = QtWidgets.QPushButton("Normative Report (EU/CZ/ES)...")
        self.btn_rep.clicked.connect(self._open_report)
        act_row.addWidget(self.btn_calc_verbose)
        act_row.addWidget(self.btn_fea)
        act_row.addWidget(self.btn_rig)
        act_row.addWidget(self.btn_rep)
        layout.addLayout(act_row)

        self.status_lbl = QtWidgets.QLabel("Ready.")
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        btns.rejected.connect(self.close)
        layout.addWidget(btns)

    def _load_initial(self):
        saved = _load_wind_input_from_study(self._study)
        self._updating = True
        idx = self.country_combo.findData(saved.country)
        if idx >= 0:
            self.country_combo.setCurrentIndex(idx)
        self._populate_country_zones(saved.country)
        wi = self.wind_zone_combo.findData(saved.wind_zone)
        if wi >= 0:
            self.wind_zone_combo.setCurrentIndex(wi)
        si = self.snow_zone_combo.findData(saved.snow_zone)
        if si >= 0:
            self.snow_zone_combo.setCurrentIndex(si)
        ti = self.terrain_combo.findData(saved.terrain_category)
        if ti >= 0:
            self.terrain_combo.setCurrentIndex(ti)
        self.alt_spin.setValue(saved.altitude_m)
        ui = self.use_combo.findData(saved.structure_use)
        if ui >= 0:
            self.use_combo.setCurrentIndex(ui)
        self.sidewalls_chk.setChecked(saved.enclosed_sidewalls)
        self.summer_chk.setChecked(saved.summer_only_no_snow)
        self._updating = False
        self._recalculate()

    def _populate_country_zones(self, country: str):
        self.city_combo.blockSignals(True)
        self.wind_zone_combo.blockSignals(True)
        self.snow_zone_combo.blockSignals(True)
        self.city_combo.clear()
        self.city_combo.addItem("— Select City / Region Preset —", None)
        for cp in CITY_PRESETS:
            if cp["country"] == country:
                self.city_combo.addItem(cp["city"], cp)

        self.wind_zone_combo.clear()
        for zid, (lbl, _vb) in WIND_ZONES[country].items():
            self.wind_zone_combo.addItem(lbl, zid)

        self.snow_zone_combo.clear()
        for sid, (lbl, _sk, _sl) in SNOW_ZONES[country].items():
            self.snow_zone_combo.addItem(lbl, sid)

        self.city_combo.blockSignals(False)
        self.wind_zone_combo.blockSignals(False)
        self.snow_zone_combo.blockSignals(False)

    def _on_country_changed(self):
        if self._updating:
            return
        self._updating = True
        self._populate_country_zones(str(self.country_combo.currentData()))
        self._updating = False
        self._recalculate()

    def _on_city_selected(self):
        if self._updating:
            return
        cp = self.city_combo.currentData()
        if not cp:
            return
        self._updating = True
        wi = self.wind_zone_combo.findData(cp["wind_zone"])
        if wi >= 0:
            self.wind_zone_combo.setCurrentIndex(wi)
        si = self.snow_zone_combo.findData(cp["snow_zone"])
        if si >= 0:
            self.snow_zone_combo.setCurrentIndex(si)
        ti = self.terrain_combo.findData(cp["terrain"])
        if ti >= 0:
            self.terrain_combo.setCurrentIndex(ti)
        self.alt_spin.setValue(float(cp["altitude_m"]))
        self._updating = False
        self._recalculate()

    def current_input(self) -> WindSnowCalcInput:
        return WindSnowCalcInput(
            country=str(self.country_combo.currentData() or "EU"),
            wind_zone=str(self.wind_zone_combo.currentData() or "EU_26"),
            snow_zone=str(self.snow_zone_combo.currentData() or "EU_S2"),
            terrain_category=str(self.terrain_combo.currentData() or "II"),
            altitude_m=float(self.alt_spin.value()),
            structure_use=str(self.use_combo.currentData() or "temporary_en13782"),
            enclosed_sidewalls=self.sidewalls_chk.isChecked(),
            summer_only_no_snow=self.summer_chk.isChecked(),
        )

    def _recalculate(self, progress_cb=None):
        if self._updating or self._mesh is None:
            return None
        inp = self.current_input()
        mat = get_membrane_material(self._mesh.material_id)
        res = calculate_tent_wind_snow_loads(
            self._mesh,
            inp,
            fabric_weight_g_m2=mat.weight_g_m2,
            progress_cb=progress_cb,
        )
        self._last_result = res
        _save_wind_input_on_study(self._study, inp, res)

        self.kpi_lbl.setText(
            f"<b style='color:#38bdf8'>{res.country} — {res.wind_code}</b><br>"
            f"z_e=<b>{res.ref_height_z_m:.1f} m</b> | Area=<b>{res.plan_area_m2:.1f} m²</b> | "
            f"v_b=<b>{res.vb_m_s:.1f} m/s</b> | c_e=<b>{res.exposure_ce:.2f}</b> | "
            f"q_p=<b style='color:#facc15'>{res.qp_kn_m2:.3f} kN/m²</b><br>"
            f"ULS Uplift=<b style='color:#fb7185'>{res.w_uplift_uls_kn_m2:+.2f}</b> | "
            f"Down=<b>{res.w_down_uls_kn_m2:+.2f}</b> | "
            f"Snow=<b>{res.snow_uls_kn_m2:.2f} kN/m²</b> (s_k={res.sk_kn_m2:.2f}, μ1={res.mu1_slope:.2f})<br>"
            f"Uplift=<b>{res.total_wind_uplift_uls_kn:.1f} kN</b> | Shear=<b>{res.total_base_shear_uls_kn:.1f} kN</b> | "
            f"Anchor=<b>{res.anchor_uplift_uls_kn:.1f} kN</b> | "
            f"Ballast=<b style='color:#4ade80'>{res.required_ballast_per_anchor_kg:.0f} kg/anc ({res.required_total_ballast_kg:.0f} kg)</b>"
        )

        self.combo_table.setRowCount(len(res.load_combinations))
        for r, c in enumerate(res.load_combinations):
            self.combo_table.setItem(r, 0, QtWidgets.QTableWidgetItem(str(c["id"])))
            self.combo_table.setItem(r, 1, QtWidgets.QTableWidgetItem(str(c["formula"])))
            self.combo_table.setItem(r, 2, QtWidgets.QTableWidgetItem(f"{c['net_pressure_kn_m2']:+.3f} kN/m²"))
            self.combo_table.setItem(r, 3, QtWidgets.QTableWidgetItem(str(c["governing_mode"])))
        self.combo_table.resizeColumnsToContents()
        return res

    def _recalculate_verbose(self):
        if self._mesh is None:
            return
        inp = self.current_input()
        res = run_with_tensile_progress(
            f"Normative Wind & Snow Calculation ({inp.country})",
            lambda cb: self._recalculate(progress_cb=cb),
            parent=self,
            subtitle=f"{inp.country} | Wind Zone {inp.wind_zone} | Snow Zone {inp.snow_zone} | Terrain Cat. {inp.terrain_category}",
            auto_close=False,
            summary_fn=lambda r: (
                f"q_p={r.qp_kn_m2:.3f} kN/m², Uplift={r.w_uplift_uls_kn_m2:+.2f} kN/m², "
                f"Ballast={r.required_ballast_per_anchor_kg:.0f} kg/anchor"
                if r is not None
                else "Calculation completed."
            ),
        )
        if res is not None:
            self.status_lbl.setText(
                f"Calculated {res.country} loads: q_p={res.qp_kn_m2:.3f} kN/m², "
                f"Uplift={res.w_uplift_uls_kn_m2:+.2f} kN/m², Ballast={res.required_ballast_per_anchor_kg:.0f} kg/anchor."
            )

    def _apply_and_run_fea(self):
        if self._mesh is None:
            return
        inp = self.current_input()
        self.status_lbl.setText(f"Running {inp.country} wind load mapping + CalculiX *NLGEOM FEA...")
        try:
            def _wind_fea_task(cb):
                res = self._recalculate(progress_cb=lambda p, m: cb(int(0.24 * p), m))
                if res is None:
                    raise RuntimeError("Wind load calculation failed.")
                cb(26, f"Mapping spatially varying {res.country} wind uplift ({res.w_uplift_uls_kn_m2:+.2f} kN/m²) onto {len(self._mesh.triangles)} triangles...")
                tri_p = build_normative_triangle_pressures_pa(self._mesh, res, case="wind_uplift_uls")
                cb(30, f"Peak triangle uplift pressure: {float(min(tri_p)):.0f} Pa to {float(max(tri_p)):.0f} Pa — launching CalculiX *NLGEOM...")
                return run_tensile_fea_for_study(
                    self._study,
                    load_case="ec1_wind_uplift",
                    wind_speed_m_s=res.vb_m_s,
                    custom_tri_pressure_pa=tri_p,
                    progress_cb=lambda p, m: cb(30 + int(0.70 * p), m),
                )

            fea = run_with_tensile_progress(
                f"Normative Wind Loads ({inp.country}) + CalculiX *NLGEOM FEA",
                _wind_fea_task,
                parent=self,
                subtitle=f"{inp.country} | Zone {inp.wind_zone} | Terrain Cat. {inp.terrain_category}",
                auto_close=False,
                summary_fn=lambda r: (
                    f"Max Disp={r.max_displacement_mm:.1f} mm, Peak Warp/Weft={r.peak_warp_kn_m:.2f}/{r.peak_weft_kn_m:.2f} kN/m, "
                    f"FoS={r.membrane_fos:.2f}"
                ),
            )
            refresh_tensile_inspector_if_open()
            self.status_lbl.setText(
                f"CalculiX converged! Max Disp = {fea.max_displacement_mm:.1f} mm, "
                f"Peak Warp/Weft = {fea.peak_warp_kn_m:.2f}/{fea.peak_weft_kn_m:.2f} kN/m, FoS = {fea.membrane_fos:.2f}."
            )
        except Exception as exc:
            self.status_lbl.setText(f"FEA Error: {exc}")

    def _open_rigging(self):
        dlg = RiggingStageBuilderDialog(self, wind_calc=self._last_result)
        dlg.exec()

    def _open_report(self):
        dlg = ComplianceReportDialog(self, wind_calc=self._last_result)
        dlg.exec()


# ---------------------------------------------------------------------------
# 2. Web-Simulator Style Tent Rigging & Modular Truss Stage Builder Dialog
# ---------------------------------------------------------------------------
class RiggingStageBuilderDialog(QtWidgets.QDialog):
    """Snap-together Tent Rigging Library & Modular Truss Stage Configurator."""

    def __init__(self, parent=None, wind_calc: Optional[WindSnowCalcResult] = None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("TensileRiggingBuilderDialog")
        self.setWindowTitle("Tent Rigging Library & Truss Stage Builder")
        self.setMinimumSize(620, 510)
        self.setStyleSheet(_groupbox_qss("TensileRiggingBuilderDialog"))
        self._doc, self._study, self._mesh = _ensure_active_study_and_mesh()
        if wind_calc is None:
            inp = _load_wind_input_from_study(self._study)
            mat = get_membrane_material(self._mesh.material_id)
            wind_calc = calculate_tent_wind_snow_loads(self._mesh, inp, fabric_weight_g_m2=mat.weight_g_m2)
        self._wind_calc = wind_calc
        self._last_rig: Optional[RiggingAssemblyResult] = _load_rigging_from_study(self._study)
        self._build_ui()
        if self._last_rig is not None:
            self._populate_bom(self._last_rig)

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)

        hdr = QtWidgets.QLabel(
            "<b>Interactive Tent Rigging Library &amp; Modular Truss Stage Builder</b><br>"
            f"<span style='color:#94a3b8'>Active Wind Load Basis ({self._wind_calc.country}): "
            f"q_p = {self._wind_calc.qp_kn_m2:.3f} kN/m² | Anchor Uplift = {self._wind_calc.anchor_uplift_uls_kn:.1f} kN | "
            f"Min Ballast = {self._wind_calc.required_ballast_per_anchor_kg:.0f} kg/anchor</span>"
        )
        hdr.setWordWrap(True)
        layout.addWidget(hdr)

        tabs = QtWidgets.QTabWidget()

        # --- TAB 1: Auto-Rig Active Tent ---
        t_rig = QtWidgets.QWidget()
        rl = QtWidgets.QVBoxLayout(t_rig)

        cfg_box = QtWidgets.QGroupBox("Snap-Together Tent Hardware Configuration")
        cf = QtWidgets.QFormLayout(cfg_box)

        self.mast_combo = QtWidgets.QComboBox()
        for p in list_rigging_parts("truss_mast"):
            if p.part_id != "truss_corner_cube_f34":
                self.mast_combo.addItem(f"{p.name} (WLL {p.wll_kn:.0f} kN, {p.mass_kg:.1f} kg/m)", p.part_id)
        cf.addRow("Trusses / Masts:", self.mast_combo)

        self.head_combo = QtWidgets.QComboBox()
        for p in list_rigging_parts("head_plate"):
            self.head_combo.addItem(f"{p.name} (WLL {p.wll_kn:.0f} kN)", p.part_id)
        self.head_combo.setCurrentIndex(2)  # corner_plate_ss316
        cf.addRow("Corner / Head Plates:", self.head_combo)

        self.tens_combo = QtWidgets.QComboBox()
        for p in list_rigging_parts("tensioner"):
            if "shackle" not in p.part_id and "swage" not in p.part_id:
                self.tens_combo.addItem(f"{p.name} (WLL {p.wll_kn:.0f} kN)", p.part_id)
        cf.addRow("Tensioners:", self.tens_combo)

        self.shackle_combo = QtWidgets.QComboBox()
        for pid in ("bow_shackle_3t25", "bow_shackle_6t5"):
            p = RIGGING_CATALOG[pid]
            self.shackle_combo.addItem(f"{p.name} (WLL {p.wll_kn:.1f} kN)", p.part_id)
        cf.addRow("Shackles (EN 13889):", self.shackle_combo)

        self.fnd_combo = QtWidgets.QComboBox()
        for p in list_rigging_parts("foundation"):
            cap = f"{p.ballast_mass_kg:.0f} kg ballast" if p.ballast_mass_kg > 0 else f"WLL {p.wll_kn:.0f} kN"
            self.fnd_combo.addItem(f"{p.name} ({cap})", p.part_id)
        cf.addRow("Foundations / Ballast:", self.fnd_combo)

        btn_auto = QtWidgets.QPushButton("1-Click Auto-Rig Active Tent (Auto-Sized for Wind Ballast)")
        btn_auto.setStyleSheet("font-weight:bold;padding:7px;")
        btn_auto.clicked.connect(self._run_auto_rig)
        cf.addRow("", btn_auto)
        rl.addWidget(cfg_box)

        self.rig_kpi = QtWidgets.QLabel("Click '1-Click Auto-Rig Active Tent' to assemble 3D trusses, plates, shackles, turnbuckles & ballast.")
        self.rig_kpi.setWordWrap(True)
        self.rig_kpi.setStyleSheet("background:#0f172a;color:#e2e8f0;padding:8px;border-radius:6px;")
        rl.addWidget(self.rig_kpi)

        self.bom_table = QtWidgets.QTableWidget(0, 5)
        self.bom_table.setHorizontalHeaderLabels(["Component", "Standard", "Qty", "WLL (kN)", "Total Mass (kg)"])
        self.bom_table.horizontalHeader().setStretchLastSection(True)
        self.bom_table.verticalHeader().setVisible(False)
        self.bom_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        rl.addWidget(self.bom_table)
        tabs.addTab(t_rig, "Auto-Rig Active Tent")

        # --- TAB 2: Modular Truss Stage Simulator ---
        t_stage = QtWidgets.QWidget()
        sf = QtWidgets.QFormLayout(t_stage)
        self.st_sx = QtWidgets.QDoubleSpinBox()
        self.st_sx.setRange(4.0, 40.0)
        self.st_sx.setValue(10.0)
        self.st_sx.setSuffix(" m")
        sf.addRow("Stage Width (Span X):", self.st_sx)

        self.st_sy = QtWidgets.QDoubleSpinBox()
        self.st_sy.setRange(4.0, 30.0)
        self.st_sy.setValue(8.0)
        self.st_sy.setSuffix(" m")
        sf.addRow("Stage Depth (Span Y):", self.st_sy)

        self.st_h = QtWidgets.QDoubleSpinBox()
        self.st_h.setRange(2.5, 14.0)
        self.st_h.setValue(5.0)
        self.st_h.setSuffix(" m")
        sf.addRow("Clear Eaves Height:", self.st_h)

        self.st_rise = QtWidgets.QDoubleSpinBox()
        self.st_rise.setRange(0.0, 6.0)
        self.st_rise.setValue(1.5)
        self.st_rise.setSuffix(" m")
        sf.addRow("Gable Roof Rise:", self.st_rise)

        bay_row = QtWidgets.QHBoxLayout()
        self.st_bx = QtWidgets.QSpinBox()
        self.st_bx.setRange(1, 6)
        self.st_bx.setValue(2)
        self.st_by = QtWidgets.QSpinBox()
        self.st_by.setRange(1, 4)
        self.st_by.setValue(1)
        bay_row.addWidget(QtWidgets.QLabel("Bays X:"))
        bay_row.addWidget(self.st_bx)
        bay_row.addWidget(QtWidgets.QLabel("Bays Y:"))
        bay_row.addWidget(self.st_by)
        sf.addRow("Modular Bays:", bay_row)

        self.st_truss = QtWidgets.QComboBox()
        self.st_truss.addItem("F34 Square Aluminum Box Truss 290x290", "truss_f34_box")
        self.st_truss.addItem("F33 Triangle Aluminum Truss 290", "truss_f33_tri")
        sf.addRow("Truss System:", self.st_truss)

        self.st_fnd = QtWidgets.QComboBox()
        self.st_fnd.addItem("Concrete Event Ballast Block 1000 kg", "ballast_concrete_1000kg")
        self.st_fnd.addItem("Water Ballast IBC Tank 1000 L", "ballast_ibc_1000l")
        self.st_fnd.addItem("Helical Ground Screw Pile (35 kN)", "helical_screw_pile")
        sf.addRow("Tower Ballast / Anchor:", self.st_fnd)

        self.st_canopy_chk = QtWidgets.QCheckBox("Drape && Form-Find PVC Tensile Canopy Roof Over Stage")
        self.st_canopy_chk.setChecked(True)
        sf.addRow("Roof Membrane:", self.st_canopy_chk)

        btn_stage = QtWidgets.QPushButton("Build Modular Truss Stage && Canopy Frame")
        btn_stage.setStyleSheet("font-weight:bold;padding:7px;")
        btn_stage.clicked.connect(self._build_stage)
        sf.addRow("", btn_stage)

        self.stage_status = QtWidgets.QLabel("Configure spans & bays, then build the complete modular 3D F34/F33 truss stage.")
        self.stage_status.setWordWrap(True)
        sf.addRow("Status:", self.stage_status)
        tabs.addTab(t_stage, "Modular Truss Stage Sim")

        # --- TAB 3: Full Rigging Component Catalog (18 Parts) ---
        t_cat = QtWidgets.QWidget()
        cl = QtWidgets.QVBoxLayout(t_cat)
        self.cat_table = QtWidgets.QTableWidget(len(RIGGING_CATALOG), 6)
        self.cat_table.setHorizontalHeaderLabels(["Part", "Category", "Standard", "WLL (kN)", "Mass", "Dimensions"])
        self.cat_table.horizontalHeader().setStretchLastSection(True)
        self.cat_table.verticalHeader().setVisible(False)
        self.cat_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.cat_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self._cat_ids = list(RIGGING_CATALOG.keys())
        for r, pid in enumerate(self._cat_ids):
            p = RIGGING_CATALOG[pid]
            self.cat_table.setItem(r, 0, QtWidgets.QTableWidgetItem(p.name))
            self.cat_table.setItem(r, 1, QtWidgets.QTableWidgetItem(p.category))
            self.cat_table.setItem(r, 2, QtWidgets.QTableWidgetItem(p.standard))
            self.cat_table.setItem(r, 3, QtWidgets.QTableWidgetItem(f"{p.wll_kn:.1f}"))
            m_txt = f"{p.mass_kg:.1f} kg/m" if p.is_per_meter else f"{p.mass_kg:.1f} kg"
            self.cat_table.setItem(r, 4, QtWidgets.QTableWidgetItem(m_txt))
            self.cat_table.setItem(r, 5, QtWidgets.QTableWidgetItem(p.dimensions_mm))
        self.cat_table.resizeColumnsToContents()
        cl.addWidget(self.cat_table)

        ins_row = QtWidgets.QHBoxLayout()
        self.cat_len = QtWidgets.QDoubleSpinBox()
        self.cat_len.setRange(0.5, 12.0)
        self.cat_len.setValue(3.0)
        self.cat_len.setSuffix(" m")
        btn_ins = QtWidgets.QPushButton("Insert Selected Component into 3D Scene")
        btn_ins.clicked.connect(self._insert_single_part)
        ins_row.addWidget(QtWidgets.QLabel("Linear Length (for trusses/masts):"))
        ins_row.addWidget(self.cat_len)
        ins_row.addWidget(btn_ins, 1)
        cl.addLayout(ins_row)
        tabs.addTab(t_cat, f"Component Library ({len(RIGGING_CATALOG)})")

        layout.addWidget(tabs)

        foot = QtWidgets.QHBoxLayout()
        btn_rep = QtWidgets.QPushButton("Generate Normative Compliance Report (EU/CZ/ES)...")
        btn_rep.clicked.connect(self._open_report)
        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        btns.rejected.connect(self.close)
        foot.addWidget(btn_rep)
        foot.addStretch()
        foot.addWidget(btns)
        layout.addLayout(foot)

    def _populate_bom(self, res: RiggingAssemblyResult):
        badge = "<b style='color:#4ade80'>PASS</b>" if res.ballast_ok else "<b style='color:#fb7185'>CHECK CAPACITY</b>"
        self.rig_kpi.setText(
            f"Built <b>{res.objects_created}</b> 3D rigging parts across <b>{res.anchor_count}</b> anchor(s) "
            f"({res.foundation_units_per_anchor}× foundation unit/anchor) | Ballast/Anchor Check: {badge}<br>"
            f"Hardware Mass: <b>{res.total_hardware_mass_kg:.1f} kg</b> | "
            f"Ballast Mass: <b>{res.total_ballast_mass_kg:.0f} kg</b> | "
            f"Total Transport Weight: <b>{res.total_system_mass_kg:.1f} kg</b>"
        )
        self.bom_table.setRowCount(len(res.bom))
        for r, b in enumerate(res.bom):
            self.bom_table.setItem(r, 0, QtWidgets.QTableWidgetItem(b.name))
            self.bom_table.setItem(r, 1, QtWidgets.QTableWidgetItem(b.standard))
            self.bom_table.setItem(r, 2, QtWidgets.QTableWidgetItem(str(b.quantity)))
            self.bom_table.setItem(r, 3, QtWidgets.QTableWidgetItem(f"{b.unit_wll_kn:.1f}"))
            self.bom_table.setItem(r, 4, QtWidgets.QTableWidgetItem(f"{b.total_mass_kg:.1f}"))
        self.bom_table.resizeColumnsToContents()

    def _run_auto_rig(self):
        try:
            def _rig_task(cb):
                cb(15, f"Snapping 3D rigging parts ({self.mast_combo.currentText()} + {self.fnd_combo.currentText()}) onto active tent...")
                res_out = auto_rig_tent_assembly(
                    self._doc,
                    self._mesh,
                    study=self._study,
                    mast_part_id=str(self.mast_combo.currentData()),
                    head_part_id=str(self.head_combo.currentData()),
                    tensioner_part_id=str(self.tens_combo.currentData()),
                    shackle_part_id=str(self.shackle_combo.currentData()),
                    foundation_part_id=str(self.fnd_combo.currentData()),
                    wind_calc=self._wind_calc,
                )
                cb(
                    100,
                    f"Built {res_out.objects_created} rigging parts across {res_out.anchor_count} anchors "
                    f"(Ballast={res_out.total_ballast_mass_kg:.0f} kg, Total={res_out.total_system_mass_kg:.1f} kg).",
                )
                return res_out

            res = run_with_tensile_progress(
                "Auto-Rigging 3D Hardware & Ballast Assembly",
                _rig_task,
                parent=self,
                subtitle=f"Mast: {self.mast_combo.currentText()} | Foundation: {self.fnd_combo.currentText()}",
                auto_close=False,
                summary_fn=lambda r: f"{r.objects_created} parts, {r.anchor_count} anchors, {r.total_system_mass_kg:.0f} kg total",
            )
            self._last_rig = res
            self._populate_bom(res)
            refresh_tensile_inspector_if_open()
            if FreeCAD.GuiUp and FreeCADGui.ActiveDocument and FreeCADGui.ActiveDocument.ActiveView:
                FreeCADGui.ActiveDocument.ActiveView.fitAll()
        except Exception as exc:
            self.rig_kpi.setText(f"Auto-Rig Error: {exc}")

    def _build_stage(self):
        try:
            def _stage_task(cb):
                cb(
                    15,
                    f"Building {self.st_sx.value():.1f} × {self.st_sy.value():.1f} m modular truss stage "
                    f"({self.st_bx.value()}×{self.st_by.value()} bays, eaves {self.st_h.value():.1f} m)...",
                )
                info_out = build_truss_stage_frame(
                    self._doc,
                    span_x_m=self.st_sx.value(),
                    span_y_m=self.st_sy.value(),
                    eaves_height_m=self.st_h.value(),
                    ridge_rise_m=self.st_rise.value(),
                    bays_x=self.st_bx.value(),
                    bays_y=self.st_by.value(),
                    truss_part_id=str(self.st_truss.currentData()),
                    foundation_part_id=str(self.st_fnd.currentData()),
                    include_canopy_tent=self.st_canopy_chk.isChecked(),
                )
                cb(
                    100,
                    f"Built {info_out['tower_count']} towers, {info_out['cube_count']} corner blocks, "
                    f"{info_out['total_truss_m']:.1f} m truss + {info_out['total_ballast_kg']:.0f} kg ballast.",
                )
                return info_out

            info = run_with_tensile_progress(
                "Build Modular Truss Stage & Canopy",
                _stage_task,
                parent=self,
                subtitle=f"{self.st_sx.value():.1f} × {self.st_sy.value():.1f} m | {self.st_truss.currentText()}",
                auto_close=False,
                summary_fn=lambda r: f"{r['tower_count']} towers, {r['total_truss_m']:.1f} m truss, {r['total_ballast_kg']:.0f} kg ballast",
            )
            if info.get("study") is not None:
                self._study = info["study"]
                new_mesh = load_mesh_from_study(self._study)
                if new_mesh is not None:
                    self._mesh = new_mesh
            refresh_tensile_inspector_if_open()
            self.stage_status.setText(
                f"Built Modular Stage: {info['tower_count']} towers, {info['cube_count']} corner blocks, "
                f"{info['total_truss_m']:.1f} m truss ({info['total_truss_mass_kg']:.0f} kg) + "
                f"{info['total_ballast_kg']:.0f} kg ballast!"
            )
            if FreeCAD.GuiUp and FreeCADGui.ActiveDocument and FreeCADGui.ActiveDocument.ActiveView:
                FreeCADGui.ActiveDocument.ActiveView.viewIsometric()
                FreeCADGui.ActiveDocument.ActiveView.fitAll()
        except Exception as exc:
            self.stage_status.setText(f"Stage Builder Error: {exc}")

    def _insert_single_part(self):
        row = self.cat_table.currentRow()
        if row < 0 or row >= len(self._cat_ids):
            row = 0
        pid = self._cat_ids[row]
        spec = RIGGING_CATALOG[pid]
        sh = build_rigging_part_shape(pid, length_m=self.cat_len.value())
        obj = self._doc.addObject("Part::Feature", f"RigPart_{pid}")
        obj.Label = spec.name
        obj.Shape = sh
        if FreeCAD.GuiUp and obj.ViewObject:
            obj.ViewObject.ShapeColor = spec.color_rgb
        self._doc.recompute()
        self.rig_kpi.setText(f"Inserted '{spec.name}' into 3D scene.")

    def _open_report(self):
        dlg = ComplianceReportDialog(self, wind_calc=self._wind_calc, rigging=self._last_rig)
        dlg.exec()


# ---------------------------------------------------------------------------
# 3. Automated EU / CZ / ES Normative Compliance Report Dialog
# ---------------------------------------------------------------------------
class ComplianceReportDialog(QtWidgets.QDialog):
    """Select Country (EU / CZ / ES), review live PASS/FAIL checks & export HTML/PDF/JSON Compliance Dossier."""

    def __init__(
        self,
        parent=None,
        wind_calc: Optional[WindSnowCalcResult] = None,
        rigging: Optional[RiggingAssemblyResult] = None,
    ):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("TensileComplianceDialog")
        self.setWindowTitle("Automated Normative Compliance Report (EU / CZ / ES)")
        self.setMinimumSize(660, 520)
        self.setStyleSheet(_groupbox_qss("TensileComplianceDialog"))
        self._doc, self._study, self._mesh = _ensure_active_study_and_mesh()
        self._rigging = rigging or _load_rigging_from_study(self._study)
        self._wind_inp = _load_wind_input_from_study(self._study)
        self._wind_calc = wind_calc
        self._build_ui()
        self._refresh_preview()

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)

        meta_box = QtWidgets.QGroupBox("Project && Jurisdiction Normative Selection")
        mf = QtWidgets.QFormLayout(meta_box)

        self.country_combo = QtWidgets.QComboBox()
        for cid in ("EU", "CZ", "ES"):
            self.country_combo.addItem(f"{cid} — {COUNTRY_METADATA[cid]['name']}", cid)
        init_c = self._wind_calc.country if self._wind_calc else self._wind_inp.country
        c_idx = self.country_combo.findData(init_c)
        if c_idx >= 0:
            self.country_combo.setCurrentIndex(c_idx)
        self.country_combo.currentIndexChanged.connect(self._on_country_changed)
        mf.addRow("Country Normative:", self.country_combo)

        self.proj_edit = QtWidgets.QLineEdit("Architectural Tensile Event Canopy")
        mf.addRow("Project Title:", self.proj_edit)

        self.site_edit = QtWidgets.QLineEdit(self._wind_calc.wind_zone_label if self._wind_calc else "")
        mf.addRow("Site / City:", self.site_edit)

        self.eng_edit = QtWidgets.QLineEdit("Structural Engineering Team")
        mf.addRow("Prepared By:", self.eng_edit)

        self.run_fea_chk = QtWidgets.QCheckBox("Run Nonlinear CalculiX (*NLGEOM) FEA automatically before exporting")
        self.run_fea_chk.setChecked(True)
        mf.addRow("Verification Mode:", self.run_fea_chk)
        layout.addWidget(meta_box)

        self.verdict_banner = QtWidgets.QLabel()
        self.verdict_banner.setWordWrap(True)
        self.verdict_banner.setStyleSheet("padding:8px 12px;border-radius:6px;font-weight:bold;")
        layout.addWidget(self.verdict_banner)

        self.chk_table = QtWidgets.QTableWidget(0, 5)
        self.chk_table.setHorizontalHeaderLabels(["ID", "Normative Check", "Design Demand (Ed)", "Util.", "Status"])
        hdr_view = self.chk_table.horizontalHeader()
        hdr_view.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        hdr_view.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        hdr_view.setSectionResizeMode(2, QtWidgets.QHeaderView.Stretch)
        hdr_view.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeToContents)
        hdr_view.setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeToContents)
        self.chk_table.verticalHeader().setVisible(False)
        self.chk_table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.chk_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        layout.addWidget(self.chk_table)

        act_row = QtWidgets.QHBoxLayout()
        btn_exp = QtWidgets.QPushButton("Export Automated Compliance Dossier (HTML + PDF + JSON)...")
        btn_exp.setStyleSheet("font-weight:bold;padding:8px;")
        btn_exp.clicked.connect(self._export_report)
        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        btns.rejected.connect(self.close)
        act_row.addWidget(btn_exp, 1)
        act_row.addWidget(btns)
        layout.addLayout(act_row)

        self.status_lbl = QtWidgets.QLabel("Ready.")
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)

    def _on_country_changed(self):
        c = str(self.country_combo.currentData())
        self._wind_inp.country = c
        self._wind_inp.wind_zone = next(iter(WIND_ZONES[c].keys()))
        self._wind_inp.snow_zone = next(iter(SNOW_ZONES[c].keys()))
        self._wind_calc = None
        self._refresh_preview()

    def _refresh_preview(self):
        if self._wind_calc is None:
            mat = get_membrane_material(self._mesh.material_id)
            self._wind_calc = calculate_tent_wind_snow_loads(self._mesh, self._wind_inp, fabric_weight_g_m2=mat.weight_g_m2)
            self.site_edit.setText(self._wind_calc.wind_zone_label)

        checks = evaluate_normative_compliance(self._mesh, self._wind_calc, fea_result=None, rigging=self._rigging)
        passed = sum(1 for c in checks if c.passed)
        all_ok = passed == len(checks)
        meta = COUNTRY_METADATA[self._wind_calc.country]

        if all_ok:
            self.verdict_banner.setStyleSheet("background:#15803d;color:#fff;padding:8px 12px;border-radius:6px;font-weight:bold;")
            self.verdict_banner.setText(f"✓ COMPLIANT ({passed}/{len(checks)} checks passed) — {meta['local_title']}")
        else:
            self.verdict_banner.setStyleSheet("background:#b91c1c;color:#fff;padding:8px 12px;border-radius:6px;font-weight:bold;")
            self.verdict_banner.setText(f"✗ ACTION REQUIRED ({passed}/{len(checks)} checks passed) — {meta['local_title']}")

        self.chk_table.setRowCount(len(checks))
        for r, ch in enumerate(checks):
            id_item = QtWidgets.QTableWidgetItem(ch.code_id)
            cat_item = QtWidgets.QTableWidgetItem(ch.category)
            cat_item.setToolTip(f"{ch.clause}\nCapacity: {ch.capacity_text}")
            dem_item = QtWidgets.QTableWidgetItem(ch.demand_text)
            dem_item.setToolTip(f"Capacity: {ch.capacity_text}\n{ch.note}")
            util_item = QtWidgets.QTableWidgetItem(f"{ch.utilization_pct:.0f}%")
            util_item.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            st_item = QtWidgets.QTableWidgetItem("PASS" if ch.passed else "FAIL")
            st_item.setTextAlignment(QtCore.Qt.AlignCenter)
            fnt = st_item.font()
            fnt.setBold(True)
            st_item.setFont(fnt)
            st_item.setForeground(QtGui.QColor("#4ade80" if ch.passed else "#fb7185"))
            self.chk_table.setItem(r, 0, id_item)
            self.chk_table.setItem(r, 1, cat_item)
            self.chk_table.setItem(r, 2, dem_item)
            self.chk_table.setItem(r, 3, util_item)
            self.chk_table.setItem(r, 4, st_item)
        self.chk_table.resizeRowsToContents()

    def _export_report(self):
        out_dir = QtWidgets.QFileDialog.getExistingDirectory(self, "Select Output Folder for Compliance Dossier")
        if not out_dir:
            return
        self.status_lbl.setText("Compiling normative calculations and compliance dossier...")
        proj_title = self.proj_edit.text().strip() or "Tensile Structure"
        site_loc = self.site_edit.text().strip()
        engineer = self.eng_edit.text().strip()
        auto_fea = self.run_fea_chk.isChecked()
        cfg_json = getattr(self._study, "StretchConfigJSON", "") if self._study is not None else ""
        try:
            def _export_task(cb):
                rep_scale = 0.68 if cfg_json else 1.0
                rep_out = generate_normative_compliance_report(
                    self._mesh,
                    self._wind_calc,
                    output_dir=out_dir,
                    project_name=proj_title,
                    site_location=site_loc,
                    engineer=engineer,
                    rigging=self._rigging,
                    auto_run_fea=auto_fea,
                    export_pdf=True,
                    progress_cb=lambda p, m: cb(int(rep_scale * p), m),
                )
                files_out = [os.path.basename(rep_out.html_path), os.path.basename(rep_out.json_path)]
                if rep_out.pdf_path:
                    files_out.append(os.path.basename(rep_out.pdf_path))
                if cfg_json:
                    from tensile_core.stretch_tent import StretchTentConfig, solve_stretch_form_finding
                    from tensile_core.stretch_tentbook import generate_en13782_tentbook

                    cb(70, "Detected Freeform Stretch Tent — compiling companion EN 13782 Structural Tentbook...")
                    st_cfg = StretchTentConfig.from_dict(json.loads(cfg_json))
                    st_res = solve_stretch_form_finding(
                        st_cfg,
                        progress_cb=lambda p, m: cb(72 + int(0.18 * p), m),
                    )
                    cb(92, "Writing EN 13782 Tentbook blueprints & PDF...")
                    tb = generate_en13782_tentbook(
                        st_cfg,
                        st_res,
                        rigging=self._rigging,
                        output_dir=out_dir,
                        country=self._wind_calc.country,
                        project_name=proj_title or "Stretch Tent EN 13782 Tentbook",
                        export_pdf=True,
                    )
                    files_out.append(os.path.basename(tb.html_path))
                    cb(100, f"Dossier + EN 13782 Tentbook exported ({len(files_out)} files).")
                return rep_out, files_out

            rep, files = run_with_tensile_progress(
                f"Automated Normative Compliance Report ({self._wind_calc.country})",
                _export_task,
                parent=self,
                subtitle=f"{proj_title} -> {out_dir}",
                auto_close=False,
                summary_fn=lambda out: f"{out[0].passed_count}/{out[0].total_checks} PASS — {', '.join(out[1])}",
            )
            self.status_lbl.setText(
                f"Exported ({rep.passed_count}/{rep.total_checks} PASS): {', '.join(files)} -> {out_dir}"
            )
        except Exception as exc:
            self.status_lbl.setText(f"Report Error: {exc}")

