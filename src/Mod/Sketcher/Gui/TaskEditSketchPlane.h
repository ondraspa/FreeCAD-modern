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

#include <Base/Placement.h>
#include <Gui/Selection/Selection.h>
#include <Gui/TaskView/TaskDialog.h>
#include <Gui/TaskView/TaskView.h>
#include <Mod/Sketcher/SketcherGlobal.h>

class QCheckBox;
class QLabel;
class QPushButton;

namespace App
{
class DocumentObject;
}  // namespace App

namespace Part
{
class Part2DObject;
}  // namespace Part

namespace SketcherGui
{

class SketcherGuiExport TaskEditSketchPlane: public Gui::TaskView::TaskBox,
                                             public Gui::SelectionObserver
{
    Q_OBJECT

public:
    explicit TaskEditSketchPlane(Part::Part2DObject* sketch, QWidget* parent = nullptr);
    ~TaskEditSketchPlane() override;

    bool applyChange();
    void restoreOriginal();

protected:
    void onSelectionChanged(const Gui::SelectionChanges& msg) override;

private:
    void updateDisplay();
    void onFlipToggled(bool checked);
    void onDetachClicked();
    bool tryAttachTo(App::DocumentObject* targetObj, const std::string& subElement);

    Part::Part2DObject* m_sketch {nullptr};

    // Original state for clean cancel
    std::vector<App::DocumentObject*> m_origTargets;
    std::vector<std::string> m_origSubs;
    long m_origMapMode {0};
    bool m_origReversed {false};
    Base::Placement m_origPlacement;

    QLabel* m_currentLabel {nullptr};
    QLabel* m_statusLabel {nullptr};
    QCheckBox* m_flipCheck {nullptr};
    QPushButton* m_detachBtn {nullptr};
    bool m_updating {false};
};

class SketcherGuiExport TaskDlgEditSketchPlane: public Gui::TaskView::TaskDialog
{
    Q_OBJECT

public:
    explicit TaskDlgEditSketchPlane(Part::Part2DObject* sketch);
    ~TaskDlgEditSketchPlane() override = default;

    QDialogButtonBox::StandardButtons getStandardButtons() const override
    {
        return QDialogButtonBox::Ok | QDialogButtonBox::Cancel;
    }

    bool accept() override;
    bool reject() override;

private:
    TaskEditSketchPlane* m_widget {nullptr};
};

}  // namespace SketcherGui
