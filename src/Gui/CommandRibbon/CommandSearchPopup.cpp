// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2026 FreeCAD Contributors                               *
 *                                                                         *
 *   This file is part of FreeCAD.                                         *
 *                                                                         *
 *   FreeCAD is free software: you can redistribute it and/or modify it    *
 *   under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation; either version 2.1 of the  *
 *   License, or (at your option) any later version.                       *
 *                                                                         *
 *   FreeCAD is distributed in the hope that it will be useful, but        *
 *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
 *   Lesser General Public License for more details.                       *
 *                                                                         *
 *   You should have received a copy of the GNU Library General Public     *
 *   License along with FreeCAD. If not, see                               *
 *   <https://www.gnu.org/licenses/>.                                      *
 *                                                                         *
 ***************************************************************************/

#include <algorithm>
#include <array>
#include <unordered_map>

#include <QAction>
#include <QApplication>
#include <QCoreApplication>
#include <QEvent>
#include <QGuiApplication>
#include <QHBoxLayout>
#include <QHideEvent>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QScreen>
#include <QTimer>
#include <QVBoxLayout>

#include <Gui/Action.h>
#include <Gui/Application.h>
#include <Gui/BitmapFactory.h>
#include <Gui/Command.h>

#include "CommandSearchPopup.h"

namespace Gui
{

namespace
{

constexpr int kPopupWidthPx = 420;
constexpr int kMaxListHeightPx = 310;
constexpr int kRowHeightPx = 30;

// CAD terminology aliases so SolidWorks / Onshape users find FreeCAD commands effortlessly
const std::unordered_map<std::string, std::vector<QString>>& commandAliasMap()
{
    static const std::unordered_map<std::string, std::vector<QString>> aliases = {
        {"PartDesign_Pad", {QStringLiteral("extrude"), QStringLiteral("boss extrude"), QStringLiteral("boss")}},
        {"PartDesign_Pocket", {QStringLiteral("cut"), QStringLiteral("extruded cut"), QStringLiteral("cut extrude")}},
        {"PartDesign_Revolution", {QStringLiteral("revolve"), QStringLiteral("revolved boss")}},
        {"PartDesign_Groove", {QStringLiteral("revolved cut"), QStringLiteral("cut revolve")}},
        {"PartDesign_Thickness", {QStringLiteral("shell"), QStringLiteral("hollow")}},
        {"PartDesign_Fillet", {QStringLiteral("round"), QStringLiteral("edge fillet")}},
        {"PartDesign_Chamfer", {QStringLiteral("bevel"), QStringLiteral("edge chamfer")}},
        {"PartDesign_Mirrored", {QStringLiteral("mirror feature"), QStringLiteral("symmetry")}},
        {"PartDesign_LinearPattern", {QStringLiteral("array"), QStringLiteral("rectangular pattern")}},
        {"PartDesign_PolarPattern", {QStringLiteral("circular pattern"), QStringLiteral("radial array")}},
        {"PartDesign_NewSketch", {QStringLiteral("sketch"), QStringLiteral("create sketch")}},
        {"PartDesign_Hole", {QStringLiteral("hole wizard"), QStringLiteral("counterbore"), QStringLiteral("countersink")}},
        {"Sketcher_Dimension", {QStringLiteral("smart dimension"), QStringLiteral("dim"), QStringLiteral("measure")}},
        {"Sketcher_Trimming", {QStringLiteral("power trim"), QStringLiteral("trim entities")}},
        {"Sketcher_ToggleConstruction", {QStringLiteral("construction"), QStringLiteral("centerline"), QStringLiteral("for construction")}},
        {"Sketcher_ConvertEntities", {QStringLiteral("convert entities"), QStringLiteral("use"), QStringLiteral("project edge"), QStringLiteral("project face")}},
        {"Sketcher_BreakExternalLink", {QStringLiteral("break link"), QStringLiteral("detach external"), QStringLiteral("unlink")}},
        {"Sketcher_LinearPattern", {QStringLiteral("linear sketch pattern"), QStringLiteral("sketch array"), QStringLiteral("pattern entities")}},
        {"Sketcher_CircularPattern", {QStringLiteral("circular sketch pattern"), QStringLiteral("polar sketch pattern"), QStringLiteral("radial pattern")}},
        {"Sketcher_ToggleGapDiagnostics", {QStringLiteral("gap diagnostics"), QStringLiteral("open contour"), QStringLiteral("t junction"), QStringLiteral("find gaps")}},
        {"Sketcher_Projection", {QStringLiteral("external geometry"), QStringLiteral("reference edge")}},
        {"Sketcher_LeaveSketch", {QStringLiteral("exit sketch"), QStringLiteral("close sketch"), QStringLiteral("finish sketch")}},
        {"Assembly_SmartMate", {QStringLiteral("mate"), QStringLiteral("quick mate"), QStringLiteral("concentric"), QStringLiteral("coincident")}},
        {"Assembly_WidthMate", {QStringLiteral("width mate"), QStringLiteral("center mate"), QStringLiteral("symmetry mate"), QStringLiteral("center between faces")}},
        {"Assembly_ExplodeScrub", {QStringLiteral("explode slider"), QStringLiteral("exploded view bar"), QStringLiteral("collapse assembly"), QStringLiteral("animate explode")}},
        {"Assembly_CreateJointFixed", {QStringLiteral("fastened mate"), QStringLiteral("rigid joint")}},
        {"Assembly_CreateJointRevolute", {QStringLiteral("hinge mate"), QStringLiteral("revolute mate")}},
        {"Assembly_CreateJointSlider", {QStringLiteral("slider mate"), QStringLiteral("prismatic")}},
        {"Assembly_InterferenceDetection", {QStringLiteral("collision"), QStringLiteral("clearance"), QStringLiteral("clash")}},
        {"Assembly_CreateBom", {QStringLiteral("bom"), QStringLiteral("bill of materials"), QStringLiteral("parts list")}},
        {"Std_AlignToSelection", {QStringLiteral("normal to"), QStringLiteral("look at"), QStringLiteral("align view")}},
        {"Std_ClarifySelection", {QStringLiteral("select other"), QStringLiteral("pick through"), QStringLiteral("clarify")}},
        {"Std_IsolateSelection", {QStringLiteral("isolate"), QStringLiteral("solo"), QStringLiteral("hide others")}},
        {"Std_ToggleAppearancesPanel", {QStringLiteral("appearances"), QStringLiteral("material swatch"), QStringLiteral("studio lighting"), QStringLiteral("paint face"), QStringLiteral("color material")}},
        {"Drawing_ExportPack", {QStringLiteral("export pack"), QStringLiteral("production export"), QStringLiteral("step stl pdf dxf bom"), QStringLiteral("manufacturing package")}},
        {"Std_ToggleClipPlane", {QStringLiteral("section view"), QStringLiteral("cross section"), QStringLiteral("slice"), QStringLiteral("capped section")}},
        {"Std_ToggleSelectionFilterBar", {QStringLiteral("selection filter"), QStringLiteral("filter faces"), QStringLiteral("filter edges"), QStringLiteral("filter vertices")}},
        {"Std_Measure", {QStringLiteral("measure"), QStringLiteral("ruler"), QStringLiteral("distance")}},
        {"Std_MassProperties", {QStringLiteral("mass properties"), QStringLiteral("weight"), QStringLiteral("volume"), QStringLiteral("inertia"), QStringLiteral("center of mass")}},
        {"Std_ToggleCenterOfMass", {QStringLiteral("center of mass"), QStringLiteral("com"), QStringLiteral("centroid")}},
        {"Part_SelectLoop", {QStringLiteral("select loop"), QStringLiteral("edge loop"), QStringLiteral("chain")}},
        {"Part_SelectCoplanarFaces", {QStringLiteral("select coplanar"), QStringLiteral("coplanar faces")}},
        {"Std_ViewFitAll", {QStringLiteral("zoom to fit"), QStringLiteral("fit all")}},
        {"Std_TransformManip", {QStringLiteral("move component"), QStringLiteral("transform"), QStringLiteral("triad")}},
        {"Drawing_MakeDrawingFromPart", {QStringLiteral("make drawing"), QStringLiteral("create drawing"), QStringLiteral("2d drawing")}},
        {"Drawing_SmartDimension", {QStringLiteral("smart dimension"), QStringLiteral("drawing dimension")}},
        {"PartDesign_SmartExtrude", {QStringLiteral("smart extrude"), QStringLiteral("auto extrude"), QStringLiteral("join cut extrude")}},
        {"PartDesign_SmartRevolve", {QStringLiteral("smart revolve"), QStringLiteral("auto revolve")}},
        {"PartDesign_SheetMetalTools", {QStringLiteral("sheet metal"), QStringLiteral("flange"), QStringLiteral("bend"), QStringLiteral("unfold"), QStringLiteral("flat pattern")}},
        {"Part_WeldmentFrame", {QStringLiteral("weldment"), QStringLiteral("structural frame"), QStringLiteral("t-slot"), QStringLiteral("4040"), QStringLiteral("shs"), QStringLiteral("cut list"), QStringLiteral("aluminum extrusion")}},
        {"Part_DfmAnalyzer", {QStringLiteral("dfm"), QStringLiteral("draft analysis"), QStringLiteral("wall thickness"), QStringLiteral("undercut"), QStringLiteral("overhang"), QStringLiteral("manufacturability")}},
        {"PartDesign_FastenerLibrary", {QStringLiteral("fastener"), QStringLiteral("bolt"), QStringLiteral("screw"), QStringLiteral("nut"), QStringLiteral("washer"), QStringLiteral("bearing")}},
        {"PartDesign_BoltedConnection", {QStringLiteral("bolted connection"), QStringLiteral("bolted joint"), QStringLiteral("hole series"), QStringLiteral("smart fasteners"), QStringLiteral("bolt circle"), QStringLiteral("pcd"), QStringLiteral("vdi 2230"), QStringLiteral("tightening torque"), QStringLiteral("preload")}},
        {"PartDesign_PowerTransmission", {QStringLiteral("gear"), QStringLiteral("spur gear"), QStringLiteral("helical gear"), QStringLiteral("planetary"), QStringLiteral("ring gear"), QStringLiteral("timing pulley"), QStringLiteral("timing belt"), QStringLiteral("gt2"), QStringLiteral("htd"), QStringLiteral("keyway"), QStringLiteral("din 6885"), QStringLiteral("iso 6336"), QStringLiteral("power transmission")}},
        {"PartDesign_ThreadTool", {QStringLiteral("thread"), QStringLiteral("cosmetic thread"), QStringLiteral("tap")}},
        {"Part_Sketch3D", {QStringLiteral("3d sketch"), QStringLiteral("spaceframe"), QStringLiteral("3d polyline")}},
        {"Part_TubeFrameSweep", {QStringLiteral("tube sweep"), QStringLiteral("pipe frame")}},
        {"Part_DirectDeleteFace", {QStringLiteral("delete face"), QStringLiteral("defeature"), QStringLiteral("heal")}},
        {"Part_DirectOffsetFace", {QStringLiteral("offset face"), QStringLiteral("push pull"), QStringLiteral("move face")}},
        {"Part_DirectSplitBody", {QStringLiteral("split body"), QStringLiteral("slice solid")}},
        {"Part_MeshToCadWizard", {QStringLiteral("mesh to cad"), QStringLiteral("stl to solid"), QStringLiteral("reverse engineer")}},
        {"Part_SurfaceDecal", {QStringLiteral("decal"), QStringLiteral("logo"), QStringLiteral("sticker")}},
        {"Interop_ExportStudio", {QStringLiteral("export studio"), QStringLiteral("3mf"), QStringLiteral("glb"), QStringLiteral("usdz"), QStringLiteral("step")}},
        {"Interop_ImportDoctor", {QStringLiteral("import doctor"), QStringLiteral("repair step"), QStringLiteral("heal import")}},
        {"BlenderBridge_Panel", {QStringLiteral("blender"), QStringLiteral("live bridge"), QStringLiteral("subd")}},
        {"FEM_ModernNewStudy", {QStringLiteral("fea"), QStringLiteral("stress analysis"), QStringLiteral("calculix"), QStringLiteral("static study")}},
        {"FEM_CfdNewStudy", {QStringLiteral("cfd"), QStringLiteral("fluid flow"), QStringLiteral("openfoam"), QStringLiteral("pipe flow"), QStringLiteral("wind tunnel")}},
        {"FEM_TopOptNewStudy", {QStringLiteral("topology optimization"), QStringLiteral("compliant mechanism"), QStringLiteral("piezo flexure")}},
        {"Stretch_DesignerDock", {QStringLiteral("stretch tent"), QStringLiteral("freeform tent"), QStringLiteral("rhi tent"), QStringLiteral("stretch studio"), QStringLiteral("knitted fabric")}},
        {"Stretch_CustomFitPolygon", {QStringLiteral("custom fit"), QStringLiteral("trapezoid"), QStringLiteral("zizkov"), QStringLiteral("keder rail"), QStringLiteral("polygon")}},
        {"Stretch_ConnectTent", {QStringLiteral("connect tent"), QStringLiteral("joining gutter"), QStringLiteral("coupled tent"), QStringLiteral("gutter v3")}},
        {"Stretch_CmtSheet", {QStringLiteral("cmt sheet"), QStringLiteral("roll strip"), QStringLiteral("1500mm"), QStringLiteral("cut sheet"), QStringLiteral("cutting sheet")}},
        {"Tensile_K3TentMacro", {QStringLiteral("k3 tent"), QStringLiteral("k3 hall"), QStringLiteral("keder hall"), QStringLiteral("pagoda"), QStringLiteral("arcum"), QStringLiteral("geodesic dome")}},
        {"Tensile_FormfinderStudio", {QStringLiteral("formfinder"), QStringLiteral("velaria"), QStringLiteral("parametric membrane"), QStringLiteral("membrane studio")}},
        {"Tensile_Mesher", {QStringLiteral("tent mesher"), QStringLiteral("membrane mesh"), QStringLiteral("fea mesh"), QStringLiteral("cfd domain")}},
        {"Tensile_StretchWorkspace", {QStringLiteral("stretch analyzer"), QStringLiteral("stretch tent window"), QStringLiteral("pole overflow")}},
        {"Tensile_NewTent", {QStringLiteral("tensile membrane"), QStringLiteral("hypar"), QStringLiteral("canopy"), QStringLiteral("shade sail")}},
        {"Tensile_WindCalculator", {QStringLiteral("wind load"), QStringLiteral("eurocode"), QStringLiteral("snow load")}},
        {"Tensile_RiggingBuilder", {QStringLiteral("truss stage"), QStringLiteral("rigging"), QStringLiteral("baseplate")}},
        {"GeoDome_StudioDock", {QStringLiteral("geodesic dome"), QStringLiteral("dome house"), QStringLiteral("double layer dome"), QStringLiteral("goodkarma"), QStringLiteral("kruschke"), QStringLiteral("event dome"), QStringLiteral("icosahedron")}},
        {"GeoDome_PartDrawings", {QStringLiteral("strut lengths"), QStringLiteral("dome drawings"), QStringLiteral("cut list"), QStringLiteral("bevel angles"), QStringLiteral("wall insulation")}},
        {"GeoDome_ToggleCutaway", {QStringLiteral("dome cutaway"), QStringLiteral("double layer cutaway"), QStringLiteral("insulation section")}},
        {"GeoDome_TechDrawSheet", {QStringLiteral("dome techdraw"), QStringLiteral("dome blueprint"), QStringLiteral("dome sheets")}},
        {"GeoDome_ExportPack", {QStringLiteral("dome dxf"), QStringLiteral("dome bom"), QStringLiteral("export dome")}},
    };
    return aliases;
}

int fuzzySubsequenceScore(const QString& needle, const QString& haystack)
{
    if (needle.isEmpty() || haystack.isEmpty()) {
        return 0;
    }
    int ni = 0;
    int consecutive = 0;
    int score = 0;
    for (int hi = 0; hi < haystack.size() && ni < needle.size(); ++hi) {
        if (haystack[hi] == needle[ni]) {
            ++ni;
            ++consecutive;
            score += 6 + consecutive * 3;
            if (hi == 0 || haystack[hi - 1] == QLatin1Char(' ') || haystack[hi - 1] == QLatin1Char('_')
                || haystack[hi - 1] == QLatin1Char('/')) {
                score += 10;
            }
        }
        else {
            consecutive = 0;
        }
    }
    return (ni == needle.size()) ? score : 0;
}

QWidget* createResultRowWidget(const CommandSearchEntry& entry)
{
    auto* row = new QWidget();
    row->setAttribute(Qt::WA_TransparentForMouseEvents, true);
    auto* layout = new QHBoxLayout(row);
    layout->setContentsMargins(6, 2, 8, 2);
    layout->setSpacing(8);

    auto* iconLabel = new QLabel(row);
    iconLabel->setFixedSize(16, 16);
    if (!entry.icon.isNull()) {
        iconLabel->setPixmap(entry.icon.pixmap(16, 16));
    }
    layout->addWidget(iconLabel);

    auto* titleLabel = new QLabel(entry.title, row);
    titleLabel->setObjectName(QStringLiteral("commandSearchItemTitle"));
    if (!entry.isActive) {
        titleLabel->setEnabled(false);
    }
    layout->addWidget(titleLabel, 1);

    if (!entry.group.isEmpty()) {
        auto* groupLabel = new QLabel(entry.group, row);
        groupLabel->setObjectName(QStringLiteral("commandSearchItemGroup"));
        layout->addWidget(groupLabel);
    }

    if (!entry.shortcut.isEmpty()) {
        auto* shortcutLabel = new QLabel(entry.shortcut, row);
        shortcutLabel->setObjectName(QStringLiteral("commandSearchItemShortcut"));
        layout->addWidget(shortcutLabel);
    }

    return row;
}

}  // namespace

CommandSearchPopup::CommandSearchPopup(QWidget* parent)
    : QFrame(parent, Qt::Popup | Qt::FramelessWindowHint)
{
    setObjectName(QStringLiteral("CommandSearchPopup"));
    setFrameShape(QFrame::StyledPanel);
    setAttribute(Qt::WA_StyledBackground, true);
    setFixedWidth(kPopupWidthPx);

    auto* root = new QVBoxLayout(this);
    root->setContentsMargins(6, 6, 6, 6);
    root->setSpacing(4);

    m_searchEdit = new QLineEdit(this);
    m_searchEdit->setObjectName(QStringLiteral("commandSearchInput"));
    m_searchEdit->setClearButtonEnabled(true);
    m_searchEdit->setPlaceholderText(
        tr("Search commands… (e.g. Extrude, Fillet, Mate, Select Other)")
    );
    m_searchEdit->installEventFilter(this);
    connect(m_searchEdit, &QLineEdit::textChanged, this, &CommandSearchPopup::onQueryChanged);
    root->addWidget(m_searchEdit);

    m_resultsList = new QListWidget(this);
    m_resultsList->setObjectName(QStringLiteral("commandSearchList"));
    m_resultsList->setUniformItemSizes(true);
    m_resultsList->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    m_resultsList->setSelectionMode(QAbstractItemView::SingleSelection);
    m_resultsList->setFocusPolicy(Qt::NoFocus);
    m_resultsList->setMaximumHeight(kMaxListHeightPx);
    connect(m_resultsList, &QListWidget::itemClicked, this, &CommandSearchPopup::onItemActivated);
    connect(m_resultsList, &QListWidget::itemActivated, this, &CommandSearchPopup::onItemActivated);
    root->addWidget(m_resultsList);

    m_hintLabel = new QLabel(
        tr("Enter to run  •  ↑↓ to navigate  •  Esc to close"),
        this
    );
    m_hintLabel->setObjectName(QStringLiteral("commandSearchHint"));
    root->addWidget(m_hintLabel);
}

QString CommandSearchPopup::stripMnemonic(const QString& text)
{
    QString out;
    out.reserve(text.size());
    for (int i = 0; i < text.size(); ++i) {
        if (text[i] == QLatin1Char('&')) {
            if (i + 1 < text.size() && text[i + 1] == QLatin1Char('&')) {
                out.append(QLatin1Char('&'));
                ++i;
            }
            continue;
        }
        out.append(text[i]);
    }
    return out.trimmed();
}

void CommandSearchPopup::collectRegisteredCommands()
{
    m_allEntries.clear();
    if (!Application::Instance) {
        return;
    }

    CommandManager& cmdMgr = Application::Instance->commandManager();
    const auto& cmds = cmdMgr.getCommands();
    m_allEntries.reserve(cmds.size());

    for (const auto& [name, cmd] : cmds) {
        if (!cmd || name.empty()) {
            continue;
        }
        // Skip purely internal separator/group-only placeholders with no label
        QString title;
        if (Action* act = cmd->getAction()) {
            title = stripMnemonic(act->text());
        }
        if (title.isEmpty() && cmd->getMenuText()) {
            title = stripMnemonic(QCoreApplication::translate(cmd->className(), cmd->getMenuText()));
        }
        if (title.isEmpty()) {
            title = QString::fromStdString(name);
        }

        QString group;
        if (cmd->getGroupName()) {
            group = QString::fromUtf8(cmd->getGroupName());
        }

        QString tooltip;
        if (cmd->getToolTipText()) {
            tooltip = QCoreApplication::translate(cmd->className(), cmd->getToolTipText());
        }

        QString shortcut;
        if (Action* act = cmd->getAction()) {
            shortcut = act->shortcut().toString(QKeySequence::NativeText);
        }
        else if (cmd->getAccel() && cmd->getAccel()[0] != '\0') {
            shortcut = QKeySequence(QString::fromUtf8(cmd->getAccel()))
                           .toString(QKeySequence::NativeText);
        }

        QIcon icon;
        if (Action* act = cmd->getAction()) {
            icon = act->icon();
        }
        if (icon.isNull() && cmd->getPixmap() && cmd->getPixmap()[0] != '\0') {
            icon = BitmapFactory().iconFromTheme(cmd->getPixmap());
        }

        CommandSearchEntry entry;
        entry.commandName = name;
        entry.title = title;
        entry.group = group;
        entry.toolTip = tooltip;
        entry.shortcut = shortcut;
        entry.icon = icon;
        // Never invoke Command::isActive() when getAction() is null: some upstream commands
        // (e.g., StdCmdExpression) assume _pcAction exists inside isActive().
        if (Action* act = cmd->getAction()) {
            entry.isActive = act->isEnabled();
        }
        else {
            entry.isActive = false;
        }
        m_allEntries.push_back(std::move(entry));
    }
}

int CommandSearchPopup::scoreEntry(const CommandSearchEntry& entry, const QString& query)
{
    const QString q = query.trimmed().toLower();
    if (q.isEmpty()) {
        // Show useful active commands first when query is empty
        int base = entry.isActive ? 50 : 10;
        const auto& aliases = commandAliasMap();
        if (aliases.contains(entry.commandName)) {
            base += 40;
        }
        return base;
    }

    const QString titleLower = entry.title.toLower();
    const QString nameLower = QString::fromStdString(entry.commandName).toLower();
    const QString groupLower = entry.group.toLower();
    const QString tipLower = entry.toolTip.toLower();

    int best = 0;

    if (titleLower == q) {
        best = std::max(best, 1000);
    }
    else if (titleLower.startsWith(q)) {
        best = std::max(best, 820);
    }
    else if (const int idx = titleLower.indexOf(q); idx >= 0) {
        const bool wordBoundary
            = (idx == 0 || titleLower[idx - 1] == QLatin1Char(' ') || titleLower[idx - 1] == QLatin1Char('/'));
        best = std::max(best, wordBoundary ? 680 : 540);
    }

    // Check CAD synonym aliases (SolidWorks / Onshape vocabulary)
    const auto& aliases = commandAliasMap();
    if (auto it = aliases.find(entry.commandName); it != aliases.end()) {
        for (const QString& alias : it->second) {
            if (alias == q) {
                best = std::max(best, 960);
            }
            else if (alias.startsWith(q)) {
                best = std::max(best, 800);
            }
            else if (alias.contains(q)) {
                best = std::max(best, 640);
            }
            else {
                const int fz = fuzzySubsequenceScore(q, alias);
                if (fz > 0) {
                    best = std::max(best, 220 + fz);
                }
            }
        }
    }

    if (nameLower.contains(q)) {
        best = std::max(best, 460);
    }
    if (groupLower.contains(q)) {
        best = std::max(best, 260);
    }
    if (tipLower.contains(q)) {
        best = std::max(best, 180);
    }

    // Multi-token AND match (e.g. "linear pat", "smart dim")
    const QStringList tokens = q.split(QLatin1Char(' '), Qt::SkipEmptyParts);
    if (tokens.size() > 1) {
        const QString combined = titleLower + QLatin1Char(' ') + nameLower + QLatin1Char(' ') + groupLower;
        bool allPresent = true;
        for (const QString& tok : tokens) {
            if (!combined.contains(tok)) {
                allPresent = false;
                break;
            }
        }
        if (allPresent) {
            best = std::max(best, 720);
        }
    }

    if (best == 0) {
        const int fzTitle = fuzzySubsequenceScore(q, titleLower);
        if (fzTitle > 0) {
            best = std::max(best, 160 + fzTitle);
        }
    }

    if (best == 0) {
        return 0;
    }

    // Strongly prioritize currently active commands so Enter launches usable tools first
    if (entry.isActive) {
        best += 150;
    }

    return best;
}

std::vector<CommandSearchEntry> CommandSearchPopup::rankEntries(
    const std::vector<CommandSearchEntry>& entries,
    const QString& query,
    std::size_t maxResults
)
{
    struct Scored
    {
        int score;
        std::size_t index;
    };
    std::vector<Scored> matches;
    matches.reserve(entries.size());

    for (std::size_t i = 0; i < entries.size(); ++i) {
        const int s = scoreEntry(entries[i], query);
        if (s > 0) {
            matches.push_back(Scored {s, i});
        }
    }

    std::stable_sort(matches.begin(), matches.end(), [&entries](const Scored& a, const Scored& b) {
        if (a.score != b.score) {
            return a.score > b.score;
        }
        return entries[a.index].title.compare(entries[b.index].title, Qt::CaseInsensitive) < 0;
    });

    const std::size_t count = std::min(maxResults, matches.size());
    std::vector<CommandSearchEntry> out;
    out.reserve(count);
    for (std::size_t i = 0; i < count; ++i) {
        out.push_back(entries[matches[i].index]);
    }
    return out;
}

void CommandSearchPopup::setEntriesForTesting(std::vector<CommandSearchEntry> entries)
{
    m_usingCustomEntries = true;
    m_allEntries = std::move(entries);
    rebuildResults(m_searchEdit ? m_searchEdit->text() : QString());
}

void CommandSearchPopup::openAt(const QPoint& anchorGlobalPos)
{
    if (!m_usingCustomEntries) {
        collectRegisteredCommands();
    }

    {
        QSignalBlocker blocker(m_searchEdit);
        m_searchEdit->clear();
    }
    rebuildResults(QString());

    adjustSize();
    const QSize sz = sizeHint().expandedTo(QSize(kPopupWidthPx, 120));
    QPoint pos = anchorGlobalPos;
    if (pos.isNull() && parentWidget()) {
        const QPoint topCenter = parentWidget()->mapToGlobal(
            QPoint((parentWidget()->width() - sz.width()) / 2, 72)
        );
        pos = topCenter;
    }

    if (const QScreen* screen = QGuiApplication::screenAt(pos)) {
        const QRect avail = screen->availableGeometry();
        pos.setX(std::clamp(pos.x(), avail.left() + 8, std::max(avail.left() + 8, avail.right() - sz.width() - 8)));
        pos.setY(std::clamp(pos.y(), avail.top() + 8, std::max(avail.top() + 8, avail.bottom() - sz.height() - 8)));
    }

    move(pos);
    show();
    raise();
    activateWindow();
    m_searchEdit->setFocus(Qt::PopupFocusReason);
}

void CommandSearchPopup::setQueryText(const QString& text)
{
    if (m_searchEdit) {
        m_searchEdit->setText(text);
    }
}

void CommandSearchPopup::onQueryChanged(const QString& text)
{
    rebuildResults(text);
}

void CommandSearchPopup::rebuildResults(const QString& query)
{
    m_resultsList->clear();
    m_filteredEntries = rankEntries(m_allEntries, query, 14);

    for (const auto& entry : m_filteredEntries) {
        auto* item = new QListWidgetItem(m_resultsList);
        item->setData(Qt::UserRole, QString::fromStdString(entry.commandName));
        item->setSizeHint(QSize(kPopupWidthPx - 18, kRowHeightPx));
        if (!entry.toolTip.isEmpty()) {
            item->setToolTip(entry.toolTip);
        }
        m_resultsList->addItem(item);
        m_resultsList->setItemWidget(item, createResultRowWidget(entry));
    }

    if (m_resultsList->count() > 0) {
        m_resultsList->setCurrentRow(0);
    }

    const int visibleRows = std::clamp(m_resultsList->count(), 1, 10);
    m_resultsList->setFixedHeight(visibleRows * kRowHeightPx + 6);
    adjustSize();
}

std::vector<std::string> CommandSearchPopup::visibleCommandNames() const
{
    std::vector<std::string> names;
    names.reserve(m_filteredEntries.size());
    for (const auto& e : m_filteredEntries) {
        names.push_back(e.commandName);
    }
    return names;
}

std::string CommandSearchPopup::triggerCurrentSelection()
{
    QListWidgetItem* item = m_resultsList->currentItem();
    if (!item && m_resultsList->count() > 0) {
        item = m_resultsList->item(0);
    }
    if (!item) {
        return {};
    }
    const QString cmdQStr = item->data(Qt::UserRole).toString();
    const std::string cmdName = cmdQStr.toStdString();
    dismiss();

    if (!cmdName.empty()) {
        Q_EMIT commandExecuted(cmdQStr);
        if (!m_usingCustomEntries && Application::Instance) {
            QTimer::singleShot(0, [cmdName]() {
                if (Application::Instance) {
                    Application::Instance->commandManager().runCommandByName(cmdName.c_str());
                }
            });
        }
    }
    return cmdName;
}

void CommandSearchPopup::onItemActivated(QListWidgetItem* item)
{
    if (!item) {
        return;
    }
    m_resultsList->setCurrentItem(item);
    triggerCurrentSelection();
}

void CommandSearchPopup::dismiss()
{
    if (isVisible()) {
        hide();
    }
}

bool CommandSearchPopup::eventFilter(QObject* watched, QEvent* event)
{
    if (watched == m_searchEdit && event->type() == QEvent::KeyPress) {
        auto* ke = static_cast<QKeyEvent*>(event);
        switch (ke->key()) {
            case Qt::Key_Escape:
                dismiss();
                return true;
            case Qt::Key_Return:
            case Qt::Key_Enter:
                triggerCurrentSelection();
                return true;
            case Qt::Key_Down:
                if (m_resultsList->count() > 0) {
                    const int next = (m_resultsList->currentRow() + 1) % m_resultsList->count();
                    m_resultsList->setCurrentRow(next);
                }
                return true;
            case Qt::Key_Up:
                if (m_resultsList->count() > 0) {
                    const int prev
                        = (m_resultsList->currentRow() - 1 + m_resultsList->count()) % m_resultsList->count();
                    m_resultsList->setCurrentRow(prev);
                }
                return true;
            default:
                break;
        }
    }
    return QFrame::eventFilter(watched, event);
}

void CommandSearchPopup::hideEvent(QHideEvent* event)
{
    QFrame::hideEvent(event);
    Q_EMIT dismissed();
}

}  // namespace Gui
