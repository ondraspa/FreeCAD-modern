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
#include <string>

#include <BRepAdaptor_Surface.hxx>
#include <TopoDS.hxx>

#include <QCheckBox>
#include <QHBoxLayout>
#include <QLabel>
#include <QPushButton>
#include <QVBoxLayout>

#include <App/Datums.h>
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <App/ElementNamingUtils.h>
#include <Gui/BitmapFactory.h>
#include <Gui/Command.h>
#include <Gui/Selection/Selection.h>
#include <Mod/Part/App/Attacher.h>
#include <Mod/Part/App/DatumFeature.h>
#include <Mod/Part/App/Part2DObject.h>
#include <Mod/Part/App/PartFeature.h>

#include "TaskEditSketchPlane.h"

namespace SketcherGui
{

namespace
{

bool isValidSketchPlaneTarget(App::DocumentObject* obj, const std::string& subElement)
{
    if (!obj) {
        return false;
    }
    if (obj->isDerivedFrom<App::Plane>() || obj->isDerivedFrom<Part::Datum>()) {
        return true;
    }
    if (!subElement.empty()) {
        if (auto* partFeat = freecad_cast<Part::Feature*>(obj)) {
            const Part::TopoShape& shape = partFeat->Shape.getShape();
            if (!shape.isNull()) {
                const TopoDS_Shape sub = shape.getSubShape(subElement.c_str(), true);
                if (!sub.IsNull() && sub.ShapeType() == TopAbs_FACE) {
                    BRepAdaptor_Surface surf(TopoDS::Face(sub), true);
                    return surf.GetType() == GeomAbs_Plane;
                }
            }
        }
    }
    return false;
}

}  // namespace

TaskEditSketchPlane::TaskEditSketchPlane(Part::Part2DObject* sketch, QWidget* parent)
    : Gui::TaskView::TaskBox(
          Gui::BitmapFactory().pixmap("Sketcher_MapSketch"),
          tr("Edit Sketch Plane"),
          true,
          parent
      )
    , m_sketch(sketch)
{
    if (m_sketch) {
        m_origTargets = m_sketch->AttachmentSupport.getValues();
        m_origSubs = m_sketch->AttachmentSupport.getSubValues(false);
        m_origMapMode = m_sketch->MapMode.getValue();
        m_origReversed = m_sketch->MapReversed.getValue();
        m_origPlacement = m_sketch->Placement.getValue();
    }

    auto* container = new QWidget(this);
    auto* layout = new QVBoxLayout(container);
    layout->setContentsMargins(4, 4, 4, 4);
    layout->setSpacing(6);

    auto* hint = new QLabel(
        tr("Click any planar face, Origin Plane, or Datum Plane in the 3D view to re-attach this sketch."),
        container
    );
    hint->setWordWrap(true);
    layout->addWidget(hint);

    m_currentLabel = new QLabel(container);
    m_currentLabel->setWordWrap(true);
    layout->addWidget(m_currentLabel);

    m_flipCheck = new QCheckBox(tr("Flip sketch normal (Reversed)"), container);
    m_flipCheck->setChecked(m_origReversed);
    connect(m_flipCheck, &QCheckBox::toggled, this, &TaskEditSketchPlane::onFlipToggled);
    layout->addWidget(m_flipCheck);

    auto* btnRow = new QHBoxLayout;
    m_detachBtn = new QPushButton(tr("Detach (Keep Current Position)"), container);
    connect(m_detachBtn, &QPushButton::clicked, this, &TaskEditSketchPlane::onDetachClicked);
    btnRow->addWidget(m_detachBtn);
    layout->addLayout(btnRow);

    m_statusLabel = new QLabel(container);
    m_statusLabel->setWordWrap(true);
    layout->addWidget(m_statusLabel);

    groupLayout()->addWidget(container);

    if (m_sketch && m_sketch->getDocument()) {
        m_sketch->getDocument()->openTransaction(QT_TRANSLATE_NOOP("Command", "Edit sketch plane"));
    }
    updateDisplay();
}

TaskEditSketchPlane::~TaskEditSketchPlane() = default;

void TaskEditSketchPlane::updateDisplay()
{
    if (!m_sketch) {
        m_currentLabel->setText(tr("No sketch selected."));
        return;
    }

    const auto& targets = m_sketch->AttachmentSupport.getValues();
    const auto subs = m_sketch->AttachmentSupport.getSubValues(false);
    if (targets.empty() || !targets.front()) {
        m_currentLabel->setText(
            tr("<b>Current plane:</b> Detached (free placement)")
        );
        m_currentLabel->setStyleSheet(QString());
        return;
    }

    const QString targetName = QString::fromUtf8(targets.front()->Label.getValue());
    const std::string sub = subs.empty() ? std::string() : subs.front();
    const bool isMissing = !sub.empty() && Data::hasMissingElement(sub.c_str());

    if (isMissing) {
        m_currentLabel->setText(
            tr("<b>Current plane:</b> %1.%2 (Missing — pick a new plane)")
                .arg(targetName, QString::fromUtf8(sub.c_str()))
        );
        m_currentLabel->setStyleSheet(QStringLiteral("color: #dc2626;"));
    }
    else if (!sub.empty()) {
        m_currentLabel->setText(
            tr("<b>Current plane:</b> %1.%2")
                .arg(targetName, QString::fromUtf8(sub.c_str()))
        );
        m_currentLabel->setStyleSheet(QString());
    }
    else {
        m_currentLabel->setText(tr("<b>Current plane:</b> %1").arg(targetName));
        m_currentLabel->setStyleSheet(QString());
    }
}

bool TaskEditSketchPlane::tryAttachTo(App::DocumentObject* targetObj, const std::string& subElement)
{
    if (!m_sketch || !targetObj || targetObj == m_sketch) {
        return false;
    }

    // Prevent circular dependencies (cannot attach sketch to a feature that depends on it)
    const auto deps = targetObj->getOutListRecursive();
    if (std::ranges::find(deps, m_sketch) != deps.end()) {
        m_statusLabel->setText(
            tr("Cannot attach to '%1' because it depends on this sketch (circular dependency).")
                .arg(QString::fromUtf8(targetObj->Label.getValue()))
        );
        m_statusLabel->setStyleSheet(QStringLiteral("color: #dc2626;"));
        return false;
    }

    if (!isValidSketchPlaneTarget(targetObj, subElement)) {
        m_statusLabel->setText(
            tr("Selected geometry is not planar. Click a planar face, Origin Plane, or Datum Plane.")
        );
        m_statusLabel->setStyleSheet(QStringLiteral("color: #d97706;"));
        return false;
    }

    m_updating = true;
    std::vector<App::DocumentObject*> newTargets {targetObj};
    std::vector<std::string> newSubs {subElement};
    m_sketch->AttachmentSupport.setValues(newTargets, newSubs);
    m_sketch->MapMode.setValue(Attacher::AttachEngine::getModeName(Attacher::mmFlatFace).c_str());
    m_sketch->MapReversed.setValue(m_flipCheck->isChecked());
    if (App::Document* doc = m_sketch->getDocument()) {
        doc->recompute();
    }
    m_updating = false;

    m_statusLabel->setText(
        tr("Previewing sketch on %1.")
            .arg(QString::fromUtf8(targetObj->Label.getValue()))
    );
    m_statusLabel->setStyleSheet(QStringLiteral("color: #16a34a;"));
    updateDisplay();
    return true;
}

void TaskEditSketchPlane::onSelectionChanged(const Gui::SelectionChanges& msg)
{
    if (m_updating || msg.Type != Gui::SelectionChanges::AddSelection || !m_sketch) {
        return;
    }
    App::Document* doc = m_sketch->getDocument();
    if (!doc || !msg.pDocName || std::strcmp(msg.pDocName, doc->getName()) != 0
        || !msg.pObjectName || !msg.pObjectName[0]) {
        return;
    }
    App::DocumentObject* pickedObj = doc->getObject(msg.pObjectName);
    if (!pickedObj || pickedObj == m_sketch) {
        return;
    }

    std::string subElt;
    if (msg.pSubName && msg.pSubName[0]) {
        const std::string fullSub(msg.pSubName);
        if (const auto dot = fullSub.rfind('.'); dot != std::string::npos) {
            const std::string objPath = fullSub.substr(0, dot + 1);
            if (App::DocumentObject* subObj = pickedObj->getSubObject(objPath.c_str())) {
                pickedObj = subObj;
            }
            subElt = fullSub.substr(dot + 1);
        }
        else {
            const char* tail = Data::findElementName(msg.pSubName);
            subElt = (tail && tail[0]) ? std::string(tail) : fullSub;
        }
    }

    if (!pickedObj || pickedObj == m_sketch) {
        return;
    }

    tryAttachTo(pickedObj, subElt);
    Gui::Selection().clearSelection();
}

void TaskEditSketchPlane::onFlipToggled(bool checked)
{
    if (m_updating || !m_sketch) {
        return;
    }
    m_sketch->MapReversed.setValue(checked);
    if (App::Document* doc = m_sketch->getDocument()) {
        doc->recompute();
    }
}

void TaskEditSketchPlane::onDetachClicked()
{
    if (!m_sketch) {
        return;
    }
    m_updating = true;
    const Base::Placement currentPlc = m_sketch->Placement.getValue();
    m_sketch->AttachmentSupport.setValues({}, {});
    m_sketch->MapMode.setValue(Attacher::AttachEngine::getModeName(Attacher::mmDeactivated).c_str());
    m_sketch->Placement.setValue(currentPlc);
    if (App::Document* doc = m_sketch->getDocument()) {
        doc->recompute();
    }
    m_updating = false;
    m_statusLabel->setText(tr("Sketch detached while preserving its 3D position."));
    m_statusLabel->setStyleSheet(QStringLiteral("color: #16a34a;"));
    updateDisplay();
}

bool TaskEditSketchPlane::applyChange()
{
    if (m_sketch && m_sketch->getDocument()) {
        m_sketch->getDocument()->recompute();
        m_sketch->getDocument()->commitTransaction();
    }
    return true;
}

void TaskEditSketchPlane::restoreOriginal()
{
    if (m_sketch) {
        m_sketch->AttachmentSupport.setValues(m_origTargets, m_origSubs);
        m_sketch->MapMode.setValue(m_origMapMode);
        m_sketch->MapReversed.setValue(m_origReversed);
        m_sketch->Placement.setValue(m_origPlacement);
        if (App::Document* doc = m_sketch->getDocument()) {
            doc->recompute();
            doc->abortTransaction();
        }
    }
}

TaskDlgEditSketchPlane::TaskDlgEditSketchPlane(Part::Part2DObject* sketch)
{
    m_widget = new TaskEditSketchPlane(sketch);
    Content.push_back(m_widget);
}

bool TaskDlgEditSketchPlane::accept()
{
    return m_widget ? m_widget->applyChange() : true;
}

bool TaskDlgEditSketchPlane::reject()
{
    if (m_widget) {
        m_widget->restoreOriginal();
    }
    return true;
}

}  // namespace SketcherGui

#include "moc_TaskEditSketchPlane.cpp"
