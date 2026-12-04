# SPDX-License-Identifier: LGPL-2.1-or-later

add_subdirectory(App)

target_sources(PartDesign_tests_run PRIVATE
        ${CMAKE_SOURCE_DIR}/src/Mod/PartDesign/Gui/Instant3DHelper.cpp
        Gui/Instant3DAndShowFinalTest.cpp
)

target_link_libraries(PartDesign_tests_run
        GTest::gtest_main
        ${Python3_LIBRARIES}
        PartDesign
        Sketcher
)
