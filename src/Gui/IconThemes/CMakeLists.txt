# SPDX-License-Identifier: LGPL-2.1-or-later

set(IconThemes_Directories
    "ModernCAD"
)

add_custom_target(IconThemes_data ALL
    SOURCES ${IconThemes_Directories}
)

fc_copy_sources(IconThemes_data "${CMAKE_BINARY_DIR}/${CMAKE_INSTALL_DATADIR}/Gui/IconThemes"
    ${IconThemes_Directories}
)

install(
    DIRECTORY
    ${IconThemes_Directories}
    DESTINATION
    ${CMAKE_INSTALL_DATADIR}/Gui/IconThemes
)
