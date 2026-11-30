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

#include <string>
#include <vector>

#include <Gui/Selection/Selection.h>
#include <Gui/TaskView/TaskDialog.h>
#include <Gui/TaskView/TaskView.h>
#include <Mod/Part/PartGlobal.h>

class QCheckBox;
class QLabel;
class QPushButton;
class QTreeWidget;
class SoSeparator;

namespace App
{
class Document;
class DocumentObject;
}  // namespace App

namespace Gui
{
class View3DInventor;
}  // namespace Gui

namespace PartGui
{

struct PartGuiExport ReferenceIssue
{
    App::DocumentObject* owner {nullptr};
    std::string propertyName;
    App::DocumentObject* targetObj {nullptr};
    std::string fullSub;
    std::string missingElement;
    int entryIndex {0};
    bool isMissingSub {false};
    std::string statusMessage;
};

struct PartGuiExport SuggestedMatch
{
    std::string elementName;
    double distanceMm {0.0};
    bool valid {false};
};

class PartGuiExport ReferenceRepairUtils
{
public:
    static std::vector<ReferenceIssue> collectIssues(App::Document* doc);
    static bool replaceMissingReference(
        const ReferenceIssue& issue,
        App::DocumentObject* newTarget,
        const std::string& newSubElement
    );
    static bool removeMissingReference(const ReferenceIssue& issue);
    static SuggestedMatch suggestClosestElement(const ReferenceIssue& issue);
};

class PartGuiExport TaskRepairReferences: public Gui::TaskView::TaskBox,
                                          public Gui::SelectionObserver
{
    Q_OBJECT

public:
    explicit TaskRepairReferences(App::Document* doc, QWidget* parent = nullptr);
    ~TaskRepairReferences() override;

    void refreshIssues();
    void clearGhostOverlay();

protected:
    void onSelectionChanged(const Gui::SelectionChanges& msg) override;

private:
    void onIssueSelectionChanged();
    void onApplySuggestion();
    void onRemoveMissing();
    void onEditFeature();
    void showGhostForIssue(const ReferenceIssue& issue);
    void updateActionButtons();

    App::Document* m_doc {nullptr};
    std::vector<ReferenceIssue> m_issues;
    SuggestedMatch m_currentSuggestion;

    QLabel* m_summaryLabel {nullptr};
    QTreeWidget* m_issueTree {nullptr};
    QLabel* m_detailLabel {nullptr};
    QCheckBox* m_pickReplaceCheck {nullptr};
    QPushButton* m_suggestBtn {nullptr};
    QPushButton* m_removeBtn {nullptr};
    QPushButton* m_editBtn {nullptr};
    QPushButton* m_refreshBtn {nullptr};

    SoSeparator* m_ghostRoot {nullptr};
    Gui::View3DInventor* m_ghostView {nullptr};
    bool m_updatingSelection {false};
};

class PartGuiExport TaskDlgRepairReferences: public Gui::TaskView::TaskDialog
{
    Q_OBJECT

public:
    explicit TaskDlgRepairReferences(App::Document* doc);
    ~TaskDlgRepairReferences() override;

    QDialogButtonBox::StandardButtons getStandardButtons() const override
    {
        return QDialogButtonBox::Close;
    }

    bool reject() override;

private:
    TaskRepairReferences* m_widget {nullptr};
};

}  // namespace PartGui
