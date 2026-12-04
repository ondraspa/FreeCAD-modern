# SPDX-License-Identifier: LGPL-2.1-or-later

add_subdirectory(App)

target_sources(Sketcher_tests_run PRIVATE
    ${CMAKE_SOURCE_DIR}/src/Mod/Sketcher/Gui/ClosedContourBuilder.cpp
    ${CMAKE_SOURCE_DIR}/src/Mod/Sketcher/Gui/MagneticSnapEngine.cpp
    Gui/ClosedContourTest.cpp
    Gui/SnapManagerTest.cpp
)

target_link_libraries(Sketcher_tests_run
    GTest::gtest_main
    ${Python3_LIBRARIES}
    Sketcher
)
