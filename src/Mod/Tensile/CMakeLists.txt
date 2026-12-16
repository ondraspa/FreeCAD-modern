# SPDX-License-Identifier: LGPL-2.1-or-later

SET(Tensile_Base_SRCS
    Init.py
    InitGui.py
    TestTensileApp.py
)

SET(Tensile_Core_SRCS
    tensile_core/__init__.py
    tensile_core/materials.py
    tensile_core/mesh_model.py
    tensile_core/presets.py
    tensile_core/form_finding.py
    tensile_core/cad_builder.py
    tensile_core/tensile_fea.py
    tensile_core/flattening.py
    tensile_core/patterning.py
    tensile_core/plotter_export.py
    tensile_core/wind_normatives.py
    tensile_core/rigging_library.py
    tensile_core/compliance_report.py
    tensile_core/stretch_physics.py
    tensile_core/stretch_sun_and_field.py
    tensile_core/freeform_rigging_catalog.py
    tensile_core/stretch_tent.py
    tensile_core/stretch_tentbook.py
    tensile_core/tent_snap.py
    tensile_core/terrain_scan.py
    tensile_core/formfinder_studio.py
    tensile_core/tensile_mesher.py
    tensile_core/cmt_sheet.py
    tensile_core/geodesic_dome.py
    tensile_core/geodesic_drawings.py
)

SET(Tensile_Gui_SRCS
    tensile_gui/__init__.py
    tensile_gui/progress_dialog.py
    tensile_gui/ui_panels.py
    tensile_gui/wind_rigging_ui.py
    tensile_gui/terrain_scan_ui.py
    tensile_gui/stretch_tent_ui.py
    tensile_gui/stretch_live_dragger.py
    tensile_gui/formfinder_live_dragger.py
    tensile_gui/formfinder_studio_ui.py
    tensile_gui/tensile_mesher_ui.py
    tensile_gui/stretch_designer_dock.py
    tensile_gui/geodesic_designer_dock.py
    tensile_gui/commands.py
)

SET(Tensile_Test_SRCS
    tensile_test/__init__.py
    tensile_test/test_tensile_core.py
    tensile_test/test_tensile_fea.py
    tensile_test/test_tensile_patterning.py
    tensile_test/test_wind_rigging_compliance.py
    tensile_test/test_stretch_tent.py
    tensile_test/test_stretch_knitted_physics.py
    tensile_test/test_stretch_sun_and_field.py
    tensile_test/test_stretch_tentbook.py
    tensile_test/test_parametric_surface.py
    tensile_test/test_freeform_rigging_and_multipole.py
    tensile_test/test_formfinder_and_mesher.py
    tensile_test/test_two_workbenches_and_gmail_specs.py
    tensile_test/test_geodesic_dome.py
)

SET(Tensile_Icon_SRCS
    Resources/icons/Tensile_Workbench.svg
    Resources/icons/Tensile_NewTent.svg
    Resources/icons/Tensile_FormfinderStudio.svg
    Resources/icons/Tensile_K3TentMacro.svg
    Resources/icons/Tensile_Mesher.svg
    Resources/icons/Tensile_StretchTent.svg
    Resources/icons/Tensile_FormFind.svg
    Resources/icons/Tensile_BuildCAD.svg
    Resources/icons/Tensile_CurvatureMap.svg
    Resources/icons/Tensile_WindCalc.svg
    Resources/icons/Tensile_RiggingBuilder.svg
    Resources/icons/Tensile_RunFEA.svg
    Resources/icons/Tensile_WindCFD.svg
    Resources/icons/Tensile_GeneratePatterns.svg
    Resources/icons/Tensile_ExportCNC.svg
    Resources/icons/Tensile_NormReport.svg
    Resources/icons/Tensile_Inspector.svg
    Resources/icons/StretchTent_Workbench.svg
    Resources/icons/Stretch_DesignerDock.svg
    Resources/icons/Stretch_CustomFit.svg
    Resources/icons/Stretch_ConnectTent.svg
    Resources/icons/Stretch_CmtSheet.svg
    Resources/icons/GeodesicDome_Workbench.svg
    Resources/icons/GeodesicDome_StudioDock.svg
    Resources/icons/GeodesicDome_Drawings.svg
    Resources/icons/GeodesicDome_Cutaway.svg
    Resources/icons/GeodesicDome_TechDraw.svg
    Resources/icons/GeodesicDome_ExportPack.svg
)

SET(Tensile_ALL_SRCS
    ${Tensile_Base_SRCS}
    ${Tensile_Core_SRCS}
    ${Tensile_Gui_SRCS}
    ${Tensile_Test_SRCS}
    ${Tensile_Icon_SRCS}
)

ADD_CUSTOM_TARGET(Tensile ALL SOURCES ${Tensile_ALL_SRCS})

fc_copy_sources(Tensile "${CMAKE_BINARY_DIR}/Mod/Tensile" ${Tensile_ALL_SRCS})

INSTALL(FILES ${Tensile_Base_SRCS} DESTINATION Mod/Tensile)
INSTALL(FILES ${Tensile_Core_SRCS} DESTINATION Mod/Tensile/tensile_core)
INSTALL(FILES ${Tensile_Gui_SRCS} DESTINATION Mod/Tensile/tensile_gui)
INSTALL(FILES ${Tensile_Test_SRCS} DESTINATION Mod/Tensile/tensile_test)
INSTALL(FILES ${Tensile_Icon_SRCS} DESTINATION Mod/Tensile/Resources/icons)
