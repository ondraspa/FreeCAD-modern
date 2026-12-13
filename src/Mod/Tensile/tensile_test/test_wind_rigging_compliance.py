# SPDX-License-Identifier: LGPL-2.1-or-later

"""Automated tests for EU/CZ/ES Wind & Snow Calculator, Tent Rigging Library/Stage Builder & Normative Compliance Report."""

from __future__ import annotations

import json
import os
import tempfile
import unittest

import FreeCAD

from tensile_core.cad_builder import create_or_update_tensile_study
from tensile_core.compliance_report import generate_normative_compliance_report
from tensile_core.form_finding import solve_form_finding
from tensile_core.presets import generate_preset
from tensile_core.rigging_library import (
    RIGGING_CATALOG,
    auto_rig_tent_assembly,
    build_rigging_part_shape,
    build_truss_stage_frame,
)
from tensile_core.wind_normatives import (
    WindSnowCalcInput,
    calculate_tent_wind_snow_loads,
)


class TestWindRiggingCompliance(unittest.TestCase):
    """Verify country-specific EU/CZ/ES wind/snow loads, 18-part rigging builder, stage sim, and compliance dossier."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("TensileWindRigTest")
        raw = generate_preset("hypar", span_x_m=8.0, span_y_m=8.0, high_z_m=4.2, low_z_m=2.4)
        ff = solve_form_finding(raw)
        self.mesh = ff.mesh
        self.study = create_or_update_tensile_study(self.doc, self.mesh, ff_result=ff, study_name="HyparTestStudy")

    def tearDown(self):
        if self.doc is not None and self.doc.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(self.doc.Name)

    def test_01_country_wind_snow_normatives_eu_cz_es(self):
        # 1. Spain (ES): Madrid Zone A vs Bilbao Zone C (CTE DB-SE-AE)
        res_es_mad = calculate_tent_wind_snow_loads(
            self.mesh,
            WindSnowCalcInput(country="ES", wind_zone="ES_A", snow_zone="ES_Z4", terrain_category="III", altitude_m=650.0, structure_use="permanent"),
        )
        res_es_bil = calculate_tent_wind_snow_loads(
            self.mesh,
            WindSnowCalcInput(country="ES", wind_zone="ES_C", snow_zone="ES_Z6", terrain_category="II", altitude_m=30.0, structure_use="permanent"),
        )
        self.assertEqual(res_es_mad.country, "ES")
        self.assertIn("CTE DB-SE-AE", res_es_mad.wind_code)
        self.assertAlmostEqual(res_es_mad.gamma_g_fav, 0.80, places=2)
        self.assertGreater(res_es_bil.qp_kn_m2, res_es_mad.qp_kn_m2)
        self.assertGreater(res_es_mad.sk_kn_m2, 0.45)  # Madrid altitude ~650m

        # 2. Czech Republic (CZ): Praha Zone I vs Krkonoše Zone V (ČSN EN NA)
        res_cz_prg = calculate_tent_wind_snow_loads(
            self.mesh,
            WindSnowCalcInput(country="CZ", wind_zone="CZ_I", snow_zone="CZ_I", terrain_category="III", altitude_m=250.0, structure_use="temporary_en13782"),
        )
        res_cz_krk = calculate_tent_wind_snow_loads(
            self.mesh,
            WindSnowCalcInput(country="CZ", wind_zone="CZ_V", snow_zone="CZ_VII", terrain_category="I", altitude_m=1250.0, structure_use="permanent"),
        )
        self.assertEqual(res_cz_prg.country, "CZ")
        self.assertIn("ČSN EN", res_cz_prg.wind_code)
        self.assertGreaterEqual(res_cz_prg.qp_kn_m2, 0.30)  # EN 13782 floor
        self.assertAlmostEqual(res_cz_krk.sk_kn_m2, 4.00, places=2)
        self.assertGreater(res_cz_krk.required_ballast_per_anchor_kg, res_cz_prg.required_ballast_per_anchor_kg)

        # 3. EU Generic + Enclosed sidewalls Cpi increase
        res_eu_open = calculate_tent_wind_snow_loads(
            self.mesh,
            WindSnowCalcInput(country="EU", wind_zone="EU_26", snow_zone="EU_S2", terrain_category="II", enclosed_sidewalls=False),
        )
        res_eu_closed = calculate_tent_wind_snow_loads(
            self.mesh,
            WindSnowCalcInput(country="EU", wind_zone="EU_26", snow_zone="EU_S2", terrain_category="II", enclosed_sidewalls=True),
        )
        self.assertGreater(abs(res_eu_closed.w_uplift_uls_kn_m2), abs(res_eu_open.w_uplift_uls_kn_m2))
        self.assertGreater(res_eu_closed.total_base_shear_uls_kn, res_eu_open.total_base_shear_uls_kn)

    def test_02_rigging_catalog_auto_rigger_and_modular_truss_stage(self):
        # Verify ALL 18+ catalog components build valid non-null OCCT 3D geometry
        self.assertGreaterEqual(len(RIGGING_CATALOG), 18)
        for pid in RIGGING_CATALOG:
            sh = build_rigging_part_shape(pid, length_m=2.0)
            self.assertFalse(sh.isNull(), f"Null geometry for rigging part {pid}")
            self.assertGreater(len(sh.Faces), 2, f"Missing faces for rigging part {pid}")

        # Auto-rig Hypar tent with F34 aluminum truss towers + concrete ballast sized for Spain Zone B!
        wc = calculate_tent_wind_snow_loads(
            self.mesh,
            WindSnowCalcInput(country="ES", wind_zone="ES_B", snow_zone="ES_Z5", terrain_category="II", structure_use="temporary_en13782"),
        )
        rig = auto_rig_tent_assembly(
            self.doc,
            self.mesh,
            study=self.study,
            mast_part_id="truss_f34_box",
            head_part_id="corner_plate_ss316",
            tensioner_part_id="turnbuckle_m16_ss",
            shackle_part_id="bow_shackle_3t25",
            foundation_part_id="ballast_concrete_1000kg",
            wind_calc=wc,
        )
        self.assertGreater(rig.objects_created, 10)
        self.assertGreaterEqual(rig.anchor_count, 4)
        self.assertGreater(rig.total_ballast_mass_kg, 0.0)
        self.assertTrue(rig.ballast_ok)
        self.assertTrue(hasattr(self.study, "RiggingPlanJSON"))

        # Modular Truss Stage Frame Builder (10m x 8m x 5m, 2x1 bays + pitched roof + form-found canopy!)
        doc_st = FreeCAD.newDocument("TrussStageTest")
        try:
            st = build_truss_stage_frame(
                doc_st,
                span_x_m=10.0,
                span_y_m=8.0,
                eaves_height_m=5.0,
                ridge_rise_m=1.5,
                bays_x=2,
                bays_y=1,
                truss_part_id="truss_f34_box",
                foundation_part_id="ballast_concrete_1000kg",
                include_canopy_tent=True,
            )
            self.assertEqual(st["tower_count"], 6)
            self.assertEqual(st["cube_count"], 6)
            self.assertGreater(st["total_truss_m"], 60.0)
            self.assertIsNotNone(st["study"])
        finally:
            FreeCAD.closeDocument(doc_st.Name)

    def test_03_automated_normative_compliance_reports_eu_cz_es_with_real_calculix(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Test full CalculiX *NLGEOM + Rigging compliance report for Spain (ES), plus analytical CZ & EU dossiers!
            wc_es = calculate_tent_wind_snow_loads(
                self.mesh,
                WindSnowCalcInput(country="ES", wind_zone="ES_A", snow_zone="ES_Z4", terrain_category="III", altitude_m=650.0, structure_use="temporary_en13782"),
            )
            rig_es = auto_rig_tent_assembly(
                self.doc, self.mesh, study=self.study, foundation_part_id="ballast_concrete_1000kg", wind_calc=wc_es
            )
            rep_es = generate_normative_compliance_report(
                self.mesh,
                wc_es,
                output_dir=tmp,
                project_name="Madrid Festival Pavilion",
                site_location="Madrid, España",
                engineer="Ing. Estructural",
                rigging=rig_es,
                auto_run_fea=True,
                export_pdf=False,
            )
            self.assertTrue(rep_es.fea_used)
            self.assertEqual(rep_es.total_checks, 6)
            self.assertTrue(rep_es.overall_compliant, f"Failed checks: {[c.to_dict() for c in rep_es.checks if not c.passed]}")
            self.assertTrue(os.path.isfile(rep_es.html_path))
            self.assertTrue(os.path.isfile(rep_es.json_path))
            html_es = open(rep_es.html_path, "r", encoding="utf-8").read()
            self.assertIn("CTE DB-SE-AE", html_es)
            self.assertIn("Madrid Festival Pavilion", html_es)
            self.assertIn("Concrete Event Ballast Block", html_es)

            # Czech Republic (CZ) report
            wc_cz = calculate_tent_wind_snow_loads(
                self.mesh,
                WindSnowCalcInput(country="CZ", wind_zone="CZ_II", snow_zone="CZ_II", terrain_category="III", altitude_m=240.0, structure_use="temporary_en13782"),
            )
            rep_cz = generate_normative_compliance_report(
                self.mesh, wc_cz, output_dir=tmp, project_name="Brno Expo Canopy", site_location="Brno, CZ", rigging=rig_es, auto_run_fea=False, export_pdf=False
            )
            html_cz = open(rep_cz.html_path, "r", encoding="utf-8").read()
            self.assertIn("ČSN EN", html_cz)
            self.assertIn("Česká republika", html_cz)

            # EU Generic report
            wc_eu = calculate_tent_wind_snow_loads(
                self.mesh,
                WindSnowCalcInput(country="EU", wind_zone="EU_26", snow_zone="EU_S2", terrain_category="II", structure_use="temporary_en13782"),
            )
            rep_eu = generate_normative_compliance_report(
                self.mesh, wc_eu, output_dir=tmp, project_name="EU Touring Stage", rigging=rig_es, auto_run_fea=False, export_pdf=False
            )
            data_eu = json.loads(open(rep_eu.json_path, "r", encoding="utf-8").read())
            self.assertEqual(data_eu["country"], "EU")
            self.assertEqual(len(data_eu["checks"]), 6)
