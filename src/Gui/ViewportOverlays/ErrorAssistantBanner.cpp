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

#include <QHBoxLayout>
#include <QLabel>
#include <QPushButton>
#include <QToolButton>
#include <QVBoxLayout>

#include "ErrorAssistantBanner.h"

namespace Gui
{

ErrorAssistantBanner::ErrorAssistantBanner(QWidget* parent)
    : QFrame(parent)
{
    setObjectName(QStringLiteral("ErrorAssistantBanner"));
    setFrameShape(QFrame::StyledPanel);
    setAttribute(Qt::WA_StyledBackground, true);

    setStyleSheet(QStringLiteral(
        "QFrame#ErrorAssistantBanner {"
        "  background: rgba(255, 251, 250, 238);"
        "  border: 1px solid rgba(239, 68, 68, 130);"
        "  border-left: 4px solid #EF4444;"
        "  border-radius: 8px;"
        "}"
        "QLabel#errorAssistantTitle {"
        "  color: #1E293B;"
        "  font-size: 12px;"
        "  font-weight: 600;"
        "}"
        "QLabel#errorAssistantRaw {"
        "  color: #64748B;"
        "  font-size: 11px;"
        "  padding-top: 2px;"
        "}"
        "QPushButton#errorAssistantFixBtn {"
        "  background: #2563EB;"
        "  color: #FFFFFF;"
        "  border: none;"
        "  border-radius: 5px;"
        "  padding: 3px 10px;"
        "  font-size: 11px;"
        "  font-weight: 600;"
        "}"
        "QPushButton#errorAssistantFixBtn:hover {"
        "  background: #1D4ED8;"
        "}"
        "QToolButton#errorAssistantDetailsBtn, QToolButton#errorAssistantCloseBtn {"
        "  background: transparent;"
        "  color: #64748B;"
        "  border: 1px solid transparent;"
        "  border-radius: 4px;"
        "  padding: 2px 6px;"
        "  font-size: 11px;"
        "}"
        "QToolButton#errorAssistantDetailsBtn:hover, QToolButton#errorAssistantCloseBtn:hover {"
        "  background: rgba(15, 23, 42, 16);"
        "  color: #0F172A;"
        "}"
    ));

    auto* outerLayout = new QVBoxLayout(this);
    outerLayout->setContentsMargins(10, 6, 8, 6);
    outerLayout->setSpacing(2);

    auto* topRow = new QHBoxLayout();
    topRow->setContentsMargins(0, 0, 0, 0);
    topRow->setSpacing(8);

    m_titleLabel = new QLabel(this);
    m_titleLabel->setObjectName(QStringLiteral("errorAssistantTitle"));
    m_titleLabel->setWordWrap(false);
    topRow->addWidget(m_titleLabel, 1);

    m_fixBtn = new QPushButton(this);
    m_fixBtn->setObjectName(QStringLiteral("errorAssistantFixBtn"));
    m_fixBtn->setCursor(Qt::PointingHandCursor);
    connect(m_fixBtn, &QPushButton::clicked, this, [this]() {
        if (!m_docName.isEmpty() && !m_objName.isEmpty() && m_actionKind != ActionKind::None) {
            Q_EMIT fixActionRequested(m_docName, m_objName, m_actionKind);
        }
    });
    topRow->addWidget(m_fixBtn);

    m_detailsBtn = new QToolButton(this);
    m_detailsBtn->setObjectName(QStringLiteral("errorAssistantDetailsBtn"));
    m_detailsBtn->setText(tr("Details ▾"));
    m_detailsBtn->setCursor(Qt::PointingHandCursor);
    connect(m_detailsBtn, &QToolButton::clicked, this, [this]() {
        m_detailsExpanded = !m_detailsExpanded;
        updateRawDetailsVisibility();
        if (parentWidget()) {
            updateGeometryInHost(parentWidget());
        }
    });
    topRow->addWidget(m_detailsBtn);

    m_closeBtn = new QToolButton(this);
    m_closeBtn->setObjectName(QStringLiteral("errorAssistantCloseBtn"));
    m_closeBtn->setText(QStringLiteral("✕"));
    m_closeBtn->setToolTip(tr("Dismiss error assistant"));
    m_closeBtn->setCursor(Qt::PointingHandCursor);
    connect(m_closeBtn, &QToolButton::clicked, this, [this]() {
        clearError();
        Q_EMIT dismissed();
    });
    topRow->addWidget(m_closeBtn);

    outerLayout->addLayout(topRow);

    m_rawDetailLabel = new QLabel(this);
    m_rawDetailLabel->setObjectName(QStringLiteral("errorAssistantRaw"));
    m_rawDetailLabel->setWordWrap(true);
    m_rawDetailLabel->hide();
    outerLayout->addWidget(m_rawDetailLabel);

    hide();
}

ErrorAssistantBanner::Diagnosis ErrorAssistantBanner::diagnoseError(
    const QString& rawError,
    const QString& objectTypeName,
    const QString& objectLabel
)
{
    Diagnosis d;
    const QString lower = rawError.toLower();
    const QString typeLower = objectTypeName.toLower();
    const QString label = objectLabel.isEmpty() ? tr("Feature") : objectLabel;

    auto containsAny = [&](std::initializer_list<const char*> needles) {
        for (const char* n : needles) {
            if (lower.contains(QLatin1String(n))) {
                return true;
            }
        }
        return false;
    };

    // 1. Open sketch wire / broken face / non-closed loop
    if (containsAny({"wire is not closed",
                     "not closed",
                     "failed to validate broken face",
                     "broken face",
                     "no planar face",
                     "cannot make face",
                     "self-intersecting wire"})) {
        d.summary = tr("%1: Sketch has an open gap or invalid loop").arg(label);
        d.detail = tr("Close open corner gaps or trim overlapping T-junctions so the sketch forms clean closed contours.");
        d.actionLabel = tr("Open Sketch & Highlight Gaps");
        d.actionKind = ActionKind::OpenSketchHighlightGaps;
        d.matchedRule = true;
        return d;
    }

    // 2. Multiple disconnected solids in a PartDesign Body
    if (containsAny({"multiple solids", "single solid", "disjoint solid", "compound not allowed"})) {
        d.summary = tr("%1: Creates disconnected solid bodies").arg(label);
        d.detail = tr("Enable Allow Compound on the Body, or adjust the feature so it touches the existing solid.");
        d.actionLabel = tr("Enable Allow Compound");
        d.actionKind = ActionKind::EnableAllowCompound;
        d.matchedRule = true;
        return d;
    }

    // 3. Out-of-scope / loose sketch outside active Body
    if (containsAny({"out of the allowed scope",
                     "outside active body",
                     "not in body",
                     "no active body",
                     "not part of any body",
                     "outside body"})) {
        d.summary = tr("%1: Referenced sketch or object is outside the active Body").arg(label);
        d.detail = tr("Move the sketch into the active Body, or use a Sub-Shape Binder for cross-body references.");
        d.actionLabel = tr("Move into Active Body");
        d.actionKind = ActionKind::MoveIntoActiveBody;
        d.matchedRule = true;
        return d;
    }

    // 4. Fillet / Chamfer geometry kernel failure
    const bool isDressUp = typeLower.contains(QLatin1String("fillet"))
        || typeLower.contains(QLatin1String("chamfer"))
        || lower.contains(QLatin1String("fillet"))
        || lower.contains(QLatin1String("chamfer"));
    if (isDressUp
        && containsAny({"brep_api",
                        "stdfail_notdone",
                        "failed to create",
                        "resulting shape is invalid",
                        "cannot compute",
                        "command not done",
                        "invalid shape"})) {
        d.summary = tr("%1: Radius or size is too large for one or more edges").arg(label);
        d.detail = tr("Open the feature to see the failing edge highlighted in red and snap to the maximum valid radius.");
        d.actionLabel = tr("Edit & Fit Max Radius");
        d.actionKind = ActionKind::EditDressUpFeature;
        d.matchedRule = true;
        return d;
    }

    // 5. Missing TopoNaming / broken attachment reference (?Face / ?Edge / missing subshape)
    if (containsAny({"?face",
                     "?edge",
                     "?vertex",
                     "cannot find",
                     "empty subshape",
                     "attachment",
                     "attacher",
                     "missing reference",
                     "invalid reference",
                     "positionbySupport",
                     "positionbysupport",
                     "no support"})) {
        d.summary = tr("%1: Referenced face or edge changed after an earlier edit").arg(label);
        d.detail = tr("Open Reference Repair to inspect the ghosted previous location and pick the replacement face or edge.");
        d.actionLabel = tr("Open Reference Repair");
        d.actionKind = ActionKind::OpenReferenceRepair;
        d.matchedRule = true;
        return d;
    }

    // 6. Conflicting / redundant / over-constrained sketch
    if (containsAny({"conflicting", "redundant", "over-constrained", "overconstrained", "malformed constraints"})) {
        d.summary = tr("%1: Conflicting or redundant sketch constraints").arg(label);
        d.detail = tr("Edit the sketch and remove one of the conflicting constraints to restore a clean solve.");
        d.actionLabel = tr("Edit Sketch");
        d.actionKind = ActionKind::SelectConflictingSketch;
        d.matchedRule = true;
        return d;
    }

    // 7. Boolean / fuse / cut / BOPAlgo failure
    if (containsAny({"bopalgo", "failed to fuse", "boolean", "cut failed", "fusion failed", "intersection failed"})) {
        d.summary = tr("%1: Boolean solid operation failed").arg(label);
        d.detail = tr("Check for coplanar grazing faces, tangent contacts, or zero-thickness overlaps.");
        d.actionLabel = tr("Edit Feature");
        d.actionKind = ActionKind::EditFeature;
        d.matchedRule = true;
        return d;
    }

    // 8. Shell / Thickness offset failure
    if (typeLower.contains(QLatin1String("thickness"))
        || containsAny({"brepoffset", "thickness", "make thick solid"})) {
        d.summary = tr("%1: Wall thickness exceeds local corner curvature").arg(label);
        d.detail = tr("Reduce wall thickness below the smallest fillet radius or try Intersection join mode.");
        d.actionLabel = tr("Edit Feature");
        d.actionKind = ActionKind::EditFeature;
        d.matchedRule = true;
        return d;
    }

    // 9. Zero-thickness / self-intersecting solid
    if (containsAny({"zero thickness", "self-intersect", "self intersect", "degenerate"})) {
        d.summary = tr("%1: Geometry self-intersects or forms zero-thickness edges").arg(label);
        d.detail = tr("Adjust dimensions slightly so solid faces overlap cleanly instead of grazing along an edge.");
        d.actionLabel = tr("Edit Feature");
        d.actionKind = ActionKind::EditFeature;
        d.matchedRule = true;
        return d;
    }

    // 10. Loft / Sweep / Pipe failure
    if (typeLower.contains(QLatin1String("loft"))
        || typeLower.contains(QLatin1String("pipe"))
        || containsAny({"loft", "sweep", "pipe", "spine", "sections"})) {
        d.summary = tr("%1: Profile sections or path could not be swept cleanly").arg(label);
        d.detail = tr("Verify profiles are closed, non-overlapping, and follow a smooth guide path without tight self-intersections.");
        d.actionLabel = tr("Edit Feature");
        d.actionKind = ActionKind::EditFeature;
        d.matchedRule = true;
        return d;
    }

    // 11. Empty profile / missing sketch
    if (containsAny({"no sketch", "profile", "no face", "empty shape", "null shape"})) {
        d.summary = tr("%1: Feature has no valid profile geometry").arg(label);
        d.detail = tr("Assign a closed sketch or planar face as the profile for this feature.");
        d.actionLabel = tr("Edit Feature");
        d.actionKind = ActionKind::EditFeature;
        d.matchedRule = true;
        return d;
    }

    // 12. Generic BRep_API / kernel fallback
    if (containsAny({"brep_api", "stdfail_notdone", "occt", "standard_"})) {
        d.summary = tr("%1: Geometry kernel could not build this feature").arg(label);
        d.detail = tr("Review the feature dimensions, direction, and referenced faces.");
        d.actionLabel = tr("Edit Feature");
        d.actionKind = ActionKind::EditFeature;
        d.matchedRule = true;
        return d;
    }

    d.summary = tr("%1: Recompute error").arg(label);
    d.detail = rawError.trimmed();
    d.actionLabel = tr("Edit Feature");
    d.actionKind = ActionKind::EditFeature;
    d.matchedRule = false;
    return d;
}

QString ErrorAssistantBanner::formatTreeErrorTooltip(
    const QString& rawError,
    const QString& objectTypeName,
    const QString& objectLabel
)
{
    const Diagnosis d = diagnoseError(rawError, objectTypeName, objectLabel);
    QString tip = d.summary;
    if (!d.detail.isEmpty() && d.detail != rawError.trimmed()) {
        tip += QStringLiteral("\n") + d.detail;
    }
    if (!rawError.trimmed().isEmpty()) {
        tip += QStringLiteral("\n\n") + tr("Kernel message: %1").arg(rawError.trimmed());
    }
    return tip;
}

void ErrorAssistantBanner::showErrorForObject(
    const QString& docName,
    const QString& objName,
    const QString& objLabel,
    const QString& objTypeName,
    const QString& rawError
)
{
    if (docName.isEmpty() || objName.isEmpty() || rawError.trimmed().isEmpty()) {
        clearError();
        return;
    }

    m_docName = docName;
    m_objName = objName;
    m_rawError = rawError.trimmed();
    m_detailsExpanded = false;

    const Diagnosis d = diagnoseError(m_rawError, objTypeName, objLabel);
    m_actionKind = d.actionKind;

    m_titleLabel->setText(QStringLiteral("⚠ %1").arg(d.summary));
    m_titleLabel->setToolTip(d.detail);

    if (!d.actionLabel.isEmpty() && d.actionKind != ActionKind::None) {
        QString btnLabel = d.actionLabel;
        btnLabel.replace(QLatin1Char('&'), QLatin1String("&&"));
        m_fixBtn->setText(btnLabel);
        m_fixBtn->show();
    }
    else {
        m_fixBtn->hide();
    }

    QString detailsText = d.detail;
    if (!m_rawError.isEmpty() && detailsText != m_rawError) {
        detailsText += QStringLiteral("  (%1)").arg(m_rawError);
    }
    m_rawDetailLabel->setText(detailsText);
    updateRawDetailsVisibility();

    show();
    raise();
    if (parentWidget()) {
        updateGeometryInHost(parentWidget());
    }
}

void ErrorAssistantBanner::clearError()
{
    m_docName.clear();
    m_objName.clear();
    m_rawError.clear();
    m_actionKind = ActionKind::None;
    m_detailsExpanded = false;
    hide();
}

bool ErrorAssistantBanner::hasActiveError() const
{
    return !m_objName.isEmpty() && !isHidden();
}

QString ErrorAssistantBanner::targetDocumentName() const
{
    return m_docName;
}

QString ErrorAssistantBanner::targetObjectName() const
{
    return m_objName;
}

ErrorAssistantBanner::ActionKind ErrorAssistantBanner::currentActionKind() const
{
    return m_actionKind;
}

QString ErrorAssistantBanner::summaryText() const
{
    return m_titleLabel ? m_titleLabel->text() : QString();
}

void ErrorAssistantBanner::updateRawDetailsVisibility()
{
    if (!m_rawDetailLabel || !m_detailsBtn) {
        return;
    }
    m_rawDetailLabel->setVisible(m_detailsExpanded);
    m_detailsBtn->setText(m_detailsExpanded ? tr("Details ▴") : tr("Details ▾"));
}

void ErrorAssistantBanner::updateGeometryInHost(QWidget* host, int topOffsetPx)
{
    if (!host || isHidden()) {
        return;
    }
    updateGeometryInRect(host->rect(), topOffsetPx);
}

void ErrorAssistantBanner::updateGeometryInRect(const QRect& viewRect, int topOffsetPx)
{
    if (isHidden() || viewRect.isEmpty()) {
        return;
    }
    const int maxW = std::clamp(viewRect.width() - 32, 320, 760);
    setMaximumWidth(maxW);
    adjustSize();
    const QSize sz = sizeHint().boundedTo(QSize(maxW, 140));
    resize(sz);
    const int x = viewRect.left() + std::max(12, (viewRect.width() - width()) / 2);
    const int y = viewRect.top() + std::max(8, topOffsetPx);
    move(x, y);
    raise();
}

}  // namespace Gui
