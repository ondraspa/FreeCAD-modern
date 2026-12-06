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
#include <cstring>
#include <string_view>

#include <QHBoxLayout>
#include <QLabel>
#include <QToolButton>

#include <App/DocumentObject.h>
#include <Gui/Selection/Selection.h>
#include <Gui/Selection/SelectionFilter.h>

#include "SelectionFilterBar.h"

namespace Gui
{

namespace
{

constexpr int kBottomCenterInsetYPx = 12;

class SubElementSelectionGate: public SelectionGate
{
public:
    explicit SubElementSelectionGate(SelectionFilterBar::FilterMode mode)
        : m_mode(mode)
    {}

    bool allow(App::Document* /*pDoc*/, App::DocumentObject* pObj, const char* sSubName) override
    {
        if (!pObj) {
            return false;
        }
        const std::string typeName(pObj->getTypeId().getName());
        return SelectionFilterBar::matchesSubElement(m_mode, typeName.c_str(), sSubName);
    }

private:
    SelectionFilterBar::FilterMode m_mode;
};

QToolButton* makeFilterBtn(const QString& text, const QString& tip, QWidget* parent)
{
    auto* btn = new QToolButton(parent);
    btn->setCheckable(true);
    btn->setFocusPolicy(Qt::NoFocus);
    btn->setText(text);
    btn->setToolTip(tip);
    return btn;
}

}  // namespace

SelectionFilterBar::SelectionFilterBar(QWidget* parent)
    : QFrame(parent)
{
    setObjectName(QStringLiteral("SelectionFilterBar"));
    setFrameShape(QFrame::StyledPanel);
    setAttribute(Qt::WA_StyledBackground, true);
    setFocusPolicy(Qt::NoFocus);
    setupUi();
    hide();
}

SelectionFilterBar::~SelectionFilterBar()
{
    removeSelectionGate();
}

void SelectionFilterBar::setupUi()
{
    setStyleSheet(QStringLiteral(
        "QFrame#SelectionFilterBar {"
        "  background-color: rgba(248, 250, 253, 232);"
        "  border: 1px solid rgba(15, 23, 42, 42);"
        "  border-radius: 9px;"
        "  color: #1e293b;"
        "}"
        "QFrame#SelectionFilterBar QLabel#selectionFilterBadge {"
        "  color: #2563eb;"
        "  font-size: 11px;"
        "  font-weight: 700;"
        "  padding: 0 4px;"
        "  background: transparent;"
        "}"
        "QFrame#SelectionFilterBar QToolButton {"
        "  background-color: rgba(255, 255, 255, 195);"
        "  border: 1px solid rgba(15, 23, 42, 32);"
        "  border-radius: 5px;"
        "  color: #1e293b;"
        "  padding: 2px 8px;"
        "  font-size: 11px;"
        "  font-weight: 600;"
        "  min-height: 20px;"
        "}"
        "QFrame#SelectionFilterBar QToolButton:hover {"
        "  background-color: rgba(226, 232, 240, 230);"
        "}"
        "QFrame#SelectionFilterBar QToolButton:checked {"
        "  background-color: rgba(37, 99, 235, 225);"
        "  border-color: rgba(29, 78, 216, 240);"
        "  color: #ffffff;"
        "}"
        "QFrame#SelectionFilterBar QToolButton#selectionFilterCloseBtn {"
        "  background: transparent;"
        "  border: none;"
        "  color: #64748b;"
        "  padding: 2px 5px;"
        "}"
        "QFrame#SelectionFilterBar QToolButton#selectionFilterCloseBtn:hover {"
        "  background-color: rgba(239, 68, 68, 35);"
        "  color: #dc2626;"
        "}"
    ));

    auto* layout = new QHBoxLayout(this);
    layout->setContentsMargins(7, 4, 7, 4);
    layout->setSpacing(4);

    m_badge = new QLabel(tr("Filter"), this);
    m_badge->setObjectName(QStringLiteral("selectionFilterBadge"));
    layout->addWidget(m_badge);

    m_btnAll = makeFilterBtn(tr("All"), tr("Allow all geometry (Esc)"), this);
    m_btnFaces = makeFilterBtn(tr("Faces (X)"), tr("Filter selection to Faces (X)"), this);
    m_btnEdges = makeFilterBtn(tr("Edges (E)"), tr("Filter selection to Edges (E)"), this);
    m_btnVertices = makeFilterBtn(tr("Vertices (V)"), tr("Filter selection to Vertices (V)"), this);
    m_btnBodies = makeFilterBtn(tr("Bodies (B)"), tr("Filter selection to Solid Bodies / Parts (B)"), this);

    m_btnClose = new QToolButton(this);
    m_btnClose->setObjectName(QStringLiteral("selectionFilterCloseBtn"));
    m_btnClose->setFocusPolicy(Qt::NoFocus);
    m_btnClose->setText(QStringLiteral("✕"));
    m_btnClose->setToolTip(tr("Clear filter and hide Selection Filter bar (Alt+F)"));

    layout->addWidget(m_btnAll);
    layout->addWidget(m_btnFaces);
    layout->addWidget(m_btnEdges);
    layout->addWidget(m_btnVertices);
    layout->addWidget(m_btnBodies);
    layout->addWidget(m_btnClose);

    connect(m_btnAll, &QToolButton::clicked, this, [this]() { setFilterMode(FilterMode::All); });
    connect(m_btnFaces, &QToolButton::clicked, this, [this]() { toggleFilterMode(FilterMode::Faces); });
    connect(m_btnEdges, &QToolButton::clicked, this, [this]() { toggleFilterMode(FilterMode::Edges); });
    connect(m_btnVertices, &QToolButton::clicked, this, [this]() { toggleFilterMode(FilterMode::Vertices); });
    connect(m_btnBodies, &QToolButton::clicked, this, [this]() { toggleFilterMode(FilterMode::Bodies); });
    connect(m_btnClose, &QToolButton::clicked, this, [this]() {
        clearFilter();
        hide();
        Q_EMIT closeRequested();
    });

    syncButtons();
}

bool SelectionFilterBar::matchesSubElement(
    FilterMode mode,
    const char* typeName,
    const char* subName
)
{
    if (mode == FilterMode::All) {
        return true;
    }

    const std::string_view sub = subName ? std::string_view(subName) : std::string_view {};
    const std::string_view type = typeName ? std::string_view(typeName) : std::string_view {};

    // Extract terminal subelement token (e.g. "Face6" from "Body.Pad.Face6")
    std::string_view terminal = sub;
    if (const auto dot = terminal.rfind('.'); dot != std::string_view::npos) {
        terminal = terminal.substr(dot + 1);
    }

    switch (mode) {
        case FilterMode::Faces:
            return terminal.starts_with("Face");
        case FilterMode::Edges:
            return terminal.starts_with("Edge");
        case FilterMode::Vertices:
            return terminal.starts_with("Vertex");
        case FilterMode::Bodies: {
            if (type.find("Body") != std::string_view::npos
                || type.find("Part::") != std::string_view::npos
                || type.find("PartDesign::") != std::string_view::npos
                || type.find("App::Link") != std::string_view::npos
                || type.find("App::Part") != std::string_view::npos) {
                return true;
            }
            return false;
        }
        case FilterMode::All:
            return true;
    }
    return true;
}

SelectionFilterBar::FilterMode SelectionFilterBar::activeFilter() const
{
    return m_mode;
}

void SelectionFilterBar::setFilterMode(FilterMode mode)
{
    if (m_mode == mode) {
        syncButtons();
        return;
    }
    m_mode = mode;
    syncButtons();
    applySelectionGate();
    Q_EMIT filterModeChanged(m_mode);
}

void SelectionFilterBar::toggleFilterMode(FilterMode mode)
{
    if (m_mode == mode) {
        setFilterMode(FilterMode::All);
    }
    else {
        setFilterMode(mode);
    }
}

void SelectionFilterBar::clearFilter()
{
    setFilterMode(FilterMode::All);
}

void SelectionFilterBar::setSuspended(bool suspended)
{
    if (m_suspended == suspended) {
        return;
    }
    m_suspended = suspended;
    if (m_suspended) {
        removeSelectionGate();
    }
    else {
        applySelectionGate();
    }
}

bool SelectionFilterBar::isSuspended() const
{
    return m_suspended;
}

bool SelectionFilterBar::hasActiveGate() const
{
    return m_gateInstalled;
}

void SelectionFilterBar::syncButtons()
{
    if (!m_btnAll) {
        return;
    }
    m_btnAll->setChecked(m_mode == FilterMode::All);
    m_btnFaces->setChecked(m_mode == FilterMode::Faces);
    m_btnEdges->setChecked(m_mode == FilterMode::Edges);
    m_btnVertices->setChecked(m_mode == FilterMode::Vertices);
    m_btnBodies->setChecked(m_mode == FilterMode::Bodies);

    if (m_mode == FilterMode::All) {
        m_badge->setText(tr("Filter"));
    }
    else if (m_mode == FilterMode::Faces) {
        m_badge->setText(tr("Filter: Faces"));
    }
    else if (m_mode == FilterMode::Edges) {
        m_badge->setText(tr("Filter: Edges"));
    }
    else if (m_mode == FilterMode::Vertices) {
        m_badge->setText(tr("Filter: Vertices"));
    }
    else if (m_mode == FilterMode::Bodies) {
        m_badge->setText(tr("Filter: Bodies"));
    }
    adjustSize();
}

void SelectionFilterBar::applySelectionGate()
{
    removeSelectionGate();
    if (m_suspended || m_mode == FilterMode::All) {
        return;
    }
    // Only install if another command/dialog does not already own a SelectionGate
    if (Selection().hasSelectionGate(nullptr)) {
        return;
    }
    Selection().addSelectionGate(new SubElementSelectionGate(m_mode), ResolveMode::NoResolve);
    m_gateInstalled = true;
}

void SelectionFilterBar::removeSelectionGate()
{
    if (!m_gateInstalled) {
        return;
    }
    Selection().rmvSelectionGate();
    m_gateInstalled = false;
}

void SelectionFilterBar::updateGeometryInRect(const QRect& hostRect)
{
    if (isHidden() || !hostRect.isValid()) {
        return;
    }
    adjustSize();
    const QSize sz = sizeHint();
    const int x = hostRect.left() + std::max(8, (hostRect.width() - sz.width()) / 2);
    const int y = std::max(hostRect.top() + 8, hostRect.bottom() - sz.height() - kBottomCenterInsetYPx);
    setGeometry(QRect(QPoint(x, y), sz));
    raise();
}

}  // namespace Gui
