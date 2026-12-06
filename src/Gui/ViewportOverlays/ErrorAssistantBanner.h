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

#pragma once

#include <QFrame>
#include <QString>

#include <FCGlobal.h>

class QLabel;
class QPushButton;
class QToolButton;
class QWidget;

namespace App
{
class DocumentObject;
}

namespace Gui
{

/**
 * Plain-language Error Assistant banner & diagnostic translator.
 *
 * Translates cryptic CAD kernel / recompute messages into concise, actionable
 * guidance with 1-click guided recovery buttons, shown as a compact light-frost
 * banner below the Heads-Up View Bar whenever a feature fails to recompute.
 *
 * The static `diagnoseError()` translator is also reused by Model Tree error
 * tooltips so hover tooltips and the viewport banner stay 100% consistent.
 */
class GuiExport ErrorAssistantBanner: public QFrame
{
    Q_OBJECT

public:
    enum class ActionKind
    {
        None,
        OpenSketchHighlightGaps,
        EnableAllowCompound,
        MoveIntoActiveBody,
        EditDressUpFeature,
        OpenReferenceRepair,
        SelectConflictingSketch,
        EditFeature,
    };

    struct Diagnosis
    {
        QString summary;
        QString detail;
        QString actionLabel;
        ActionKind actionKind {ActionKind::None};
        bool matchedRule {false};
    };

    explicit ErrorAssistantBanner(QWidget* parent = nullptr);
    ~ErrorAssistantBanner() override = default;

    /// Pure diagnostic translator (unit-testable headlessly and reused by Tree tooltips).
    static Diagnosis diagnoseError(
        const QString& rawError,
        const QString& objectTypeName = QString(),
        const QString& objectLabel = QString()
    );

    /// Format a multi-line tooltip combining plain-language explanation and raw kernel error.
    static QString formatTreeErrorTooltip(
        const QString& rawError,
        const QString& objectTypeName,
        const QString& objectLabel
    );

    void showErrorForObject(
        const QString& docName,
        const QString& objName,
        const QString& objLabel,
        const QString& objTypeName,
        const QString& rawError
    );

    void clearError();
    bool hasActiveError() const;

    QString targetDocumentName() const;
    QString targetObjectName() const;
    ActionKind currentActionKind() const;
    QString summaryText() const;

    void updateGeometryInHost(QWidget* host, int topOffsetPx = 46);
    void updateGeometryInRect(const QRect& viewRect, int topOffsetPx = 46);

Q_SIGNALS:
    void fixActionRequested(
        const QString& docName,
        const QString& objName,
        Gui::ErrorAssistantBanner::ActionKind actionKind
    );
    void dismissed();

private:
    void updateRawDetailsVisibility();

    QLabel* m_titleLabel {nullptr};
    QLabel* m_rawDetailLabel {nullptr};
    QPushButton* m_fixBtn {nullptr};
    QToolButton* m_detailsBtn {nullptr};
    QToolButton* m_closeBtn {nullptr};

    QString m_docName;
    QString m_objName;
    QString m_rawError;
    ActionKind m_actionKind {ActionKind::None};
    bool m_detailsExpanded {false};
};

}  // namespace Gui
