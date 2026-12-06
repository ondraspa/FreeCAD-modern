// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2012 Jan Rheinländer                                    *
 *                                   <jrheinlaender@users.sourceforge.net> *
 *                                                                         *
 *   This file is part of the FreeCAD CAx development system.              *
 *                                                                         *
 *   This library is free software; you can redistribute it and/or         *
 *   modify it under the terms of the GNU Library General Public           *
 *   License as published by the Free Software Foundation; either          *
 *   version 2 of the License, or (at your option) any later version.      *
 *                                                                         *
 *   This library  is distributed in the hope that it will be useful,      *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
 *   GNU Library General Public License for more details.                  *
 *                                                                         *
 *   You should have received a copy of the GNU Library General Public     *
 *   License along with this library; see the file COPYING.LIB. If not,    *
 *   write to the Free Software Foundation, Inc., 59 Temple Place,         *
 *   Suite 330, Boston, MA  02111-1307, USA                                *
 *                                                                         *
 ***************************************************************************/

#include <algorithm>
#include <cmath>
#include <deque>
#include <set>
#include <string_view>

#include <BRepAdaptor_Curve.hxx>
#include <BRepCheck_Analyzer.hxx>
#include <BRepFilletAPI_MakeChamfer.hxx>
#include <BRepFilletAPI_MakeFillet.hxx>
#include <BRep_Tool.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopTools_IndexedDataMapOfShapeListOfShape.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopoDS.hxx>
#include <gp_Dir.hxx>
#include <gp_Pnt.hxx>
#include <gp_Vec.hxx>

#include <Inventor/nodes/SoAnnotation.h>
#include <Inventor/nodes/SoCoordinate3.h>
#include <Inventor/nodes/SoDrawStyle.h>
#include <Inventor/nodes/SoGroup.h>
#include <Inventor/nodes/SoLightModel.h>
#include <Inventor/nodes/SoLineSet.h>
#include <Inventor/nodes/SoMaterial.h>
#include <Inventor/nodes/SoSeparator.h>

#include <QAction>
#include <QCheckBox>
#include <QFrame>
#include <QHBoxLayout>
#include <QLabel>
#include <QListWidgetItem>
#include <QPushButton>
#include <QVBoxLayout>

#include <App/Application.h>
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <App/ElementNamingUtils.h>
#include <App/Transactions.h>
#include <Gui/Command.h>
#include <Gui/MainWindow.h>
#include <Gui/Selection/Selection.h>
#include <Gui/Tools.h>
#include <Gui/View3DInventor.h>
#include <Gui/View3DInventorViewer.h>
#include <Mod/PartDesign/App/Body.h>
#include <Mod/PartDesign/App/FeatureChamfer.h>
#include <Mod/PartDesign/App/FeatureFillet.h>
#include <Mod/PartDesign/Gui/ReferenceSelection.h>

#include "TaskDressUpParameters.h"

FC_LOG_LEVEL_INIT("PartDesign", true, true)

using namespace std::literals::string_view_literals;

using namespace PartDesignGui;
using namespace Gui;


/* TRANSLATOR PartDesignGui::TaskDressUpParameters */

TaskDressUpParameters::TaskDressUpParameters(
    ViewProviderDressUp* DressUpView,
    bool selectEdges,
    bool selectFaces,
    bool selectSolids,
    bool solidNoSubShapes,
    QWidget* parent
)
    : TaskFeatureParameters(DressUpView, parent, DressUpView->featureIcon(), DressUpView->menuName)
    , proxy(nullptr)
    , deleteAction(nullptr)
    , addAllEdgesAction(nullptr)
    , allowFaces(selectFaces)
    , allowEdges(selectEdges)
    , allowSolids(selectSolids)
    , solidNoSubShapes(solidNoSubShapes)
    , DressUpView(DressUpView)
{
    // remember initial transaction ID
    transactionID = DressUpView->getObject()->getDocument()->getBookedTransactionID();

    selectionMode = none;
}

TaskDressUpParameters::~TaskDressUpParameters()
{
    clearFailingEdgeOverlay();
    // make sure to remove selection gate in all cases
    Gui::Selection().rmvSelectionGate();
}

void TaskDressUpParameters::setupTransaction()
{
    if (DressUpView.expired()) {
        return;
    }

    int tid = DressUpView->getObject()->getDocument()->getBookedTransactionID();
    if (tid != App::NullTransaction && tid == transactionID) {
        return;
    }

    // open a transaction if none is active
    // where is this transaction committed - theo-vt?
    std::string n("Edit ");
    n += DressUpView->getObject()->Label.getValue();
    transactionID = DressUpView->getObject()->getDocument()->openTransaction(n.c_str());
}

void TaskDressUpParameters::referenceSelected(const SelectionChanges& msg, QListWidget* widget)
{
    if (std::strcmp(msg.pDocName, DressUpView->getObject()->getDocument()->getName()) != 0) {
        return;
    }

    Selection().clearSelection();

    PartDesign::DressUp* pcDressUp = DressUpView->getObject<PartDesign::DressUp>();

    App::DocumentObject* base = this->getBase();

    if (std::strcmp(msg.pObjectName, base->getNameInDocument()) != 0) {
        return;
    }

    const std::string_view subName {msg.pSubName};
    std::vector<std::string> refs = pcDressUp->Base.getSubValues();

    const bool convertFaceToSolid = subName.starts_with("Face") && !allowFaces && allowSolids;
    const bool convertEdgeToSolid = subName.starts_with("Edge") && !allowEdges && allowSolids;

    if (convertFaceToSolid || convertEdgeToSolid) {
        const auto* feature = dynamic_cast<const Part::Feature*>(base);

        if (feature) {
            const Part::TopoShape& topoShape = feature->Shape.getShape();
            const TopoDS_Shape& shape = topoShape.getShape();

            // TopoDS_Shape -> SolidN name.
            TopTools_IndexedMapOfShape solids;
            TopExp::MapShapes(shape, TopAbs_SOLID, solids);

            // Face/Edge -> Containing solid
            TopTools_IndexedDataMapOfShapeListOfShape ancestors;

            const TopAbs_ShapeEnum subShapeType = convertFaceToSolid ? TopAbs_FACE : TopAbs_EDGE;

            TopExp::MapShapesAndAncestors(shape, subShapeType, TopAbs_SOLID, ancestors);

            const TopoDS_Shape selected = topoShape.getSubShape(msg.pSubName, true);

            if (!selected.IsNull() && ancestors.Contains(selected)) {
                const auto& solidAncestors = ancestors.FindFromKey(selected);

                if (!solidAncestors.IsEmpty()) {
                    const int solidIndex = solids.FindIndex(solidAncestors.First());

                    if (solidIndex > 0) {
                        const std::string solidName = "Solid" + std::to_string(solidIndex);

                        const auto solidIt = std::ranges::find(refs, solidName);

                        if (solidIt != refs.end()) {
                            // toggle solid off
                            refs.erase(solidIt);

                            removeItemFromListWidget(widget, solidName.c_str());
                        }
                        else {
                            if (solidNoSubShapes) {
                                // replace faces/edges of the same solid if needed
                                TopTools_IndexedMapOfShape faces;
                                TopTools_IndexedMapOfShape edges;

                                TopExp::MapShapes(shape, TopAbs_FACE, faces);
                                TopExp::MapShapes(shape, TopAbs_EDGE, edges);

                                const TopoDS_Shape& solid = solids(solidIndex);

                                for (TopExp_Explorer exp(solid, TopAbs_FACE); exp.More(); exp.Next()) {
                                    const int faceIndex = faces.FindIndex(exp.Current());

                                    if (faceIndex > 0) {
                                        const std::string faceName = "Face"
                                            + std::to_string(faceIndex);

                                        if (const auto it = std::ranges::find(refs, faceName);
                                            it != refs.end()) {

                                            refs.erase(it);

                                            removeItemFromListWidget(widget, faceName.c_str());
                                        }
                                    }
                                }

                                for (TopExp_Explorer exp(solid, TopAbs_EDGE); exp.More(); exp.Next()) {
                                    const int edgeIndex = edges.FindIndex(exp.Current());

                                    if (edgeIndex > 0) {
                                        const std::string edgeName = "Edge"
                                            + std::to_string(edgeIndex);

                                        if (const auto it = std::ranges::find(refs, edgeName);
                                            it != refs.end()) {

                                            refs.erase(it);

                                            removeItemFromListWidget(widget, edgeName.c_str());
                                        }
                                    }
                                }
                            }

                            refs.push_back(solidName);

                            widget->addItem(QString::fromStdString(solidName));
                        }

                        updateFeature(pcDressUp, refs);
                        return;
                    }
                }
            }
        }
    }

    // normal face/edge selection (with optional SolidWorks-style tangent edge propagation)
    const std::string subNameStr(subName);
    std::vector<std::string> targets;
    if (allowEdges && subName.starts_with("Edge") && tangentPropagationCheck
        && tangentPropagationCheck->isChecked()) {
        if (const Part::Feature* base = getBase()) {
            targets = collectTangentEdgeChain(base->Shape.getShape(), subNameStr);
        }
    }
    if (targets.empty()) {
        targets.push_back(subNameStr);
    }

    const bool removing = (std::ranges::find(refs, subName) != refs.end());
    for (const auto& target : targets) {
        if (removing) {
            if (const auto f = std::ranges::find(refs, target); f != refs.end()) {
                refs.erase(f);
                removeItemFromListWidget(widget, target.c_str());
            }
        }
        else {
            if (std::ranges::find(refs, target) == refs.end()) {
                refs.emplace_back(target);
                widget->addItem(QString::fromStdString(target));
            }
        }
    }

    updateFeature(pcDressUp, refs);
    highlightMissingReferences(widget);
}

void TaskDressUpParameters::convertSelectionToSolids(
    QListWidget* widget,
    const bool edgesEnabled,
    const bool facesEnabled
)
{
    PartDesign::DressUp* pcDressUp = DressUpView->getObject<PartDesign::DressUp>();
    std::vector<std::string> refs = pcDressUp->Base.getSubValues();
    convertSelectionToSolids(refs, edgesEnabled, facesEnabled);
    updateFeature(pcDressUp, refs);

    if (widget) {
        QSignalBlocker block(widget);
        widget->clear();
        for (const auto& name : refs) {
            widget->addItem(QString::fromStdString(name));
        }
    }
}

void TaskDressUpParameters::convertSelectionToSolids(
    std::vector<std::string>& refs,
    const bool edgesEnabled,
    const bool facesEnabled
) const
{
    const auto* feature = dynamic_cast<const Part::Feature*>(this->getBase());

    if (!feature) {
        return;
    }

    const Part::TopoShape& topoShape = feature->Shape.getShape();
    const TopoDS_Shape& shape = topoShape.getShape();

    TopTools_IndexedMapOfShape solids;
    TopExp::MapShapes(shape, TopAbs_SOLID, solids);

    TopTools_IndexedDataMapOfShapeListOfShape edgeToSolids;
    TopTools_IndexedDataMapOfShapeListOfShape faceToSolids;

    if (edgesEnabled) {
        TopExp::MapShapesAndAncestors(shape, TopAbs_EDGE, TopAbs_SOLID, edgeToSolids);
    }
    if (facesEnabled) {
        TopExp::MapShapesAndAncestors(shape, TopAbs_FACE, TopAbs_SOLID, faceToSolids);
    }

    std::vector<std::string> convertedRefs;
    convertedRefs.reserve(refs.size());

    for (const std::string& ref : refs) {
        const std::string_view refView {ref};

        const bool isEdge = edgesEnabled && refView.starts_with("Edge"sv);
        const bool isFace = facesEnabled && refView.starts_with("Face"sv);

        if (!isEdge && !isFace) {
            convertedRefs.push_back(ref);
            continue;
        }

        const TopoDS_Shape selected = topoShape.getSubShape(ref.c_str(), true);

        if (selected.IsNull()) {
            convertedRefs.push_back(ref);
            continue;
        }

        const auto& ancestors = isEdge ? edgeToSolids : faceToSolids;

        if (!ancestors.Contains(selected)) {
            convertedRefs.push_back(ref);
            continue;
        }

        for (const TopoDS_Shape& solid : ancestors.FindFromKey(selected)) {
            const int solidIndex = solids.FindIndex(solid);

            if (solidIndex > 0) {
                const std::string solidName = "Solid" + std::to_string(solidIndex);

                if (std::ranges::find(convertedRefs, solidName) == convertedRefs.end()) {
                    convertedRefs.push_back(solidName);
                }
            }
        }
    }

    refs = std::move(convertedRefs);
}

void TaskDressUpParameters::convertSelectionToElements(
    QListWidget* widget,
    const bool edgesEnabled,
    const bool facesEnabled
)
{
    PartDesign::DressUp* pcDressUp = DressUpView->getObject<PartDesign::DressUp>();
    std::vector<std::string> refs = pcDressUp->Base.getSubValues();
    convertSelectionToElements(refs, edgesEnabled, facesEnabled);
    updateFeature(pcDressUp, refs);

    if (widget) {
        QSignalBlocker block(widget);
        widget->clear();
        for (const auto& name : refs) {
            widget->addItem(QString::fromStdString(name));
        }
    }
}

void TaskDressUpParameters::convertSelectionToElements(
    std::vector<std::string>& refs,
    const bool edgesEnabled,
    const bool facesEnabled
) const
{
    const auto* feature = dynamic_cast<const Part::Feature*>(this->getBase());

    if (!feature) {
        return;
    }

    const Part::TopoShape& topoShape = feature->Shape.getShape();
    const TopoDS_Shape& shape = topoShape.getShape();

    TopTools_IndexedMapOfShape faces;
    TopTools_IndexedMapOfShape edges;

    if (facesEnabled) {
        TopExp::MapShapes(shape, TopAbs_FACE, faces);
    }
    if (edgesEnabled) {
        TopExp::MapShapes(shape, TopAbs_EDGE, edges);
    }

    std::vector<std::string> convertedRefs;
    convertedRefs.reserve(refs.size());

    for (const std::string& ref : refs) {
        const std::string_view refView {ref};

        if (!refView.starts_with("Solid"sv)) {
            convertedRefs.push_back(ref);
            continue;
        }

        const TopoDS_Shape solid = topoShape.getSubShape(ref.c_str(), true);

        if (solid.IsNull()) {
            convertedRefs.push_back(ref);
            continue;
        }

        if (facesEnabled) {
            for (TopExp_Explorer exp(solid, TopAbs_FACE); exp.More(); exp.Next()) {
                const int faceIndex = faces.FindIndex(exp.Current());

                if (faceIndex > 0) {
                    const std::string faceName = "Face" + std::to_string(faceIndex);

                    if (std::ranges::find(convertedRefs, faceName) == convertedRefs.end()) {
                        convertedRefs.push_back(faceName);
                    }
                }
            }
        }

        if (edgesEnabled) {
            for (TopExp_Explorer exp(solid, TopAbs_EDGE); exp.More(); exp.Next()) {
                const int edgeIndex = edges.FindIndex(exp.Current());

                if (edgeIndex > 0) {
                    const std::string edgeName = "Edge" + std::to_string(edgeIndex);

                    if (std::ranges::find(convertedRefs, edgeName) == convertedRefs.end()) {
                        convertedRefs.push_back(edgeName);
                    }
                }
            }
        }
    }

    refs = std::move(convertedRefs);
}

void TaskDressUpParameters::addAllEdges(QListWidget* widget)
{
    Q_UNUSED(widget)

    if (DressUpView.expired()) {
        return;
    }

    PartDesign::DressUp* pcDressUp = DressUpView->getObject<PartDesign::DressUp>();
    App::DocumentObject* base = pcDressUp->Base.getValue();
    if (!base) {
        return;
    }
    int count = Part::Feature::getTopoShape(
                    base,
                    Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform
    )
                    .countSubShapes(TopAbs_EDGE);
    auto subValues = pcDressUp->Base.getSubValues(false);
    std::size_t len = subValues.size();
    for (int i = 0; i < count; ++i) {
        std::string name = "Edge" + std::to_string(i + 1);
        if (std::find(subValues.begin(), subValues.begin() + len, name) == subValues.begin() + len) {
            subValues.push_back(name);
        }
    }
    if (subValues.size() == len) {
        return;
    }
    try {
        setupTransaction();
        pcDressUp->Base.setValue(base, subValues);
    }
    catch (Base::Exception& e) {
        e.reportException();
    }
}

void TaskDressUpParameters::deleteRef(QListWidget* widget)
{
    // delete any selections since the reference(s) being deleted might be highlighted
    Gui::Selection().clearSelection();

    // get the list of items to be deleted
    QList<QListWidgetItem*> selectedList = widget->selectedItems();

    PartDesign::DressUp* pcDressUp = DressUpView->getObject<PartDesign::DressUp>();
    std::vector<std::string> refs = pcDressUp->Base.getSubValues();

    // delete the selection backwards to assure the list index keeps valid for the deletion
    QSignalBlocker block(widget);
    for (int i = selectedList.count() - 1; i > -1; i--) {
        // the ref index is the same as the listWidgetReferences index
        // so we can erase using the row number of the element to be deleted
        int rowNumber = widget->row(selectedList.at(i));
        refs.erase(refs.begin() + rowNumber);
        widget->model()->removeRow(rowNumber);
    }

    updateFeature(pcDressUp, refs);
}

void TaskDressUpParameters::updateFeature(
    PartDesign::DressUp* pcDressUp,
    const std::vector<std::string>& refs
)
{
    if (selectionMode == refSel) {
        DressUpView->highlightReferences(false);
    }

    setupTransaction();
    pcDressUp->Base.setValue(pcDressUp->Base.getValue(), refs);
    pcDressUp->recomputeFeature();
    if (selectionMode == refSel) {
        DressUpView->highlightReferences(true);
    }
    else {
        hideOnError();
    }
}

void TaskDressUpParameters::onButtonRefSel(bool checked)
{
    setSelectionMode(checked ? refSel : none);
}

void TaskDressUpParameters::doubleClicked(QListWidgetItem* item)
{
    // executed when the user double-clicks on any item in the list
    // shows the fillets as they are -> useful to switch out of selection mode

    Q_UNUSED(item)
    wasDoubleClicked = true;

    // assure we are not in selection mode
    setSelectionMode(none);

    // enable next possible single-click event after double-click time passed
    QTimer::singleShot(
        QApplication::doubleClickInterval(),
        this,
        &TaskDressUpParameters::itemClickedTimeout
    );
}

void TaskDressUpParameters::setSelection(QListWidgetItem* current)
{
    // executed when the user selected an item in the list (but double-clicked it)
    // highlights the currently selected item

    if (current == nullptr) {
        setSelectionMode(none);
        return;
    }

    if (!wasDoubleClicked) {
        // we treat it as single-click event once the QApplication double-click time is passed
        QTimer::singleShot(
            QApplication::doubleClickInterval(),
            this,
            &TaskDressUpParameters::itemClickedTimeout
        );

        // name of the item
        std::string subName = current->text().toStdString();
        // get the document name
        std::string docName = DressUpView->getObject()->getDocument()->getName();
        // get the name of the body we are in
        Part::BodyBase* body = PartDesign::Body::findBodyOf(DressUpView->getObject());
        if (body) {
            std::string objName = body->getNameInDocument();

            // Enter selection mode
            if (selectionMode == none) {
                setSelectionMode(refSel);
            }
            else {
                Gui::Selection().clearSelection();
            }

            // highlight the selected item
            bool block = this->blockSelection(true);
            tryAddSelection(docName, objName, subName);
            this->blockSelection(block);
        }
    }
}

void TaskDressUpParameters::tryAddSelection(
    const std::string& doc,
    const std::string& obj,
    const std::string& sub
)
{
    try {
        Gui::Selection().addSelection(doc.c_str(), obj.c_str(), sub.c_str(), 0, 0, 0);
    }
    catch (const Base::Exception& e) {
        e.reportException();
    }
    catch (const Standard_Failure& e) {
        Base::Console().error("OCC error: {}\n", e.GetMessageString());
    }
}

QString TaskDressUpParameters::startSelectionLabel()
{
    return tr("Select");
}

QString TaskDressUpParameters::stopSelectionLabel()
{
    return tr("Confirm Selection");
}

void TaskDressUpParameters::itemClickedTimeout()
{
    // executed after double-click time passed
    wasDoubleClicked = false;
}

void TaskDressUpParameters::createAddAllEdgesAction(QListWidget* parentList)
{
    // creates a context menu, a shortcut for it and connects it to a slot function

    addAllEdgesAction = new QAction(tr("Add All Edges"), this);
    addAllEdgesAction->setShortcut(QKeySequence(QStringLiteral("Ctrl+Shift+A")));
    // display shortcut behind the context menu entry
    addAllEdgesAction->setShortcutVisibleInContextMenu(true);
    parentList->addAction(addAllEdgesAction);
    addAllEdgesAction->setStatusTip(
        tr("Adds all edges to the list box (only when in add selection mode)")
    );
    parentList->setContextMenuPolicy(Qt::ActionsContextMenu);
}

void TaskDressUpParameters::createDeleteAction(QListWidget* parentList)
{
    // creates a context menu, a shortcut for it and connects it to a slot function

    deleteAction = new QAction(tr("Remove"), this);
    deleteAction->setShortcut(Gui::QtTools::deleteKeySequence());

    // display shortcut behind the context menu entry
    deleteAction->setShortcutVisibleInContextMenu(true);
    parentList->addAction(deleteAction);
    parentList->setContextMenuPolicy(Qt::ActionsContextMenu);
    parentList->installEventFilter(this);
}

void TaskDressUpParameters::setupSolidWorksHelpers(QListWidget* parentList)
{
    if (!parentList || !groupLayout()) {
        return;
    }

    auto* bar = new QWidget(this);
    auto* row = new QHBoxLayout(bar);
    row->setContentsMargins(0, 2, 0, 0);
    row->setSpacing(6);

    tangentPropagationCheck = new QCheckBox(tr("Tangent propagation"), bar);
    tangentPropagationCheck->setChecked(true);
    tangentPropagationCheck->setToolTip(
        tr("Automatically extends edge selection along smooth tangent-connected sharp edges")
    );
    row->addWidget(tangentPropagationCheck);

    row->addStretch(1);

    removeMissingButton = new QPushButton(tr("Remove Missing"), bar);
    removeMissingButton->setToolTip(
        tr("Removes unresolved ?Edge/?Face entries so valid edges can recompute immediately")
    );
    removeMissingButton->setStyleSheet(QStringLiteral("color: #dc2626; font-weight: 600;"));
    removeMissingButton->setVisible(false);
    connect(removeMissingButton, &QPushButton::clicked, this, [this, parentList]() {
        removeMissingReferences(parentList);
    });
    row->addWidget(removeMissingButton);

    groupLayout()->addWidget(bar);

    trackedListWidget = parentList;

    safetyNetBanner = new QFrame(this);
    safetyNetBanner->setObjectName(QStringLiteral("DressUpSafetyNetBanner"));
    safetyNetBanner->setFrameShape(QFrame::StyledPanel);
    safetyNetBanner->setStyleSheet(QStringLiteral(
        "QFrame#DressUpSafetyNetBanner {"
        "  background-color: rgba(254, 242, 242, 238);"
        "  border: 1px solid rgba(239, 68, 68, 170);"
        "  border-radius: 8px;"
        "}"
        "QFrame#DressUpSafetyNetBanner QLabel {"
        "  color: #7f1d1d;"
        "  font-size: 11px;"
        "  font-weight: 600;"
        "  background: transparent;"
        "}"
        "QFrame#DressUpSafetyNetBanner QPushButton {"
        "  background-color: rgba(255, 255, 255, 235);"
        "  color: #0f172a;"
        "  border: 1px solid rgba(148, 163, 184, 180);"
        "  border-radius: 5px;"
        "  padding: 2px 8px;"
        "  font-size: 11px;"
        "  font-weight: 600;"
        "}"
        "QFrame#DressUpSafetyNetBanner QPushButton:hover {"
        "  background-color: #dbeafe;"
        "  border-color: #3b82f6;"
        "}"
        "QFrame#DressUpSafetyNetBanner QPushButton#safetyNetUseMaxBtn {"
        "  background-color: #2563eb;"
        "  color: #ffffff;"
        "  border-color: #1d4ed8;"
        "}"
    ));
    auto* bannerLayout = new QVBoxLayout(safetyNetBanner);
    bannerLayout->setContentsMargins(8, 6, 8, 6);
    bannerLayout->setSpacing(4);

    safetyNetLabel = new QLabel(safetyNetBanner);
    safetyNetLabel->setObjectName(QStringLiteral("safetyNetLabel"));
    safetyNetLabel->setWordWrap(true);
    bannerLayout->addWidget(safetyNetLabel);

    auto* btnRow = new QHBoxLayout();
    btnRow->setContentsMargins(0, 0, 0, 0);
    btnRow->setSpacing(6);

    safetyNetUseMaxBtn = new QPushButton(tr("Use Max Size"), safetyNetBanner);
    safetyNetUseMaxBtn->setObjectName(QStringLiteral("safetyNetUseMaxBtn"));
    connect(safetyNetUseMaxBtn, &QPushButton::clicked, this, [this]() {
        if (lastSuggestedMaxSize > 0.0) {
            applySuggestedSize(lastSuggestedMaxSize);
        }
    });
    btnRow->addWidget(safetyNetUseMaxBtn);

    safetyNetDropBtn = new QPushButton(tr("Drop Failing Edge"), safetyNetBanner);
    safetyNetDropBtn->setObjectName(QStringLiteral("safetyNetDropBtn"));
    connect(safetyNetDropBtn, &QPushButton::clicked, this, [this]() { dropFailingEdges(); });
    btnRow->addWidget(safetyNetDropBtn);
    btnRow->addStretch(1);
    bannerLayout->addLayout(btnRow);

    safetyNetBanner->hide();
    groupLayout()->addWidget(safetyNetBanner);

    highlightMissingReferences(parentList);
}

void TaskDressUpParameters::highlightMissingReferences(QListWidget* parentList)
{
    if (!parentList) {
        return;
    }
    int missingCount = 0;
    for (int i = 0; i < parentList->count(); ++i) {
        QListWidgetItem* item = parentList->item(i);
        if (!item) {
            continue;
        }
        const std::string text = item->text().toStdString();
        const bool isMissing = Data::hasMissingElement(text.c_str());
        if (isMissing) {
            ++missingCount;
            item->setForeground(QColor(220, 38, 38));
            QFont f = item->font();
            f.setItalic(true);
            item->setFont(f);
            item->setToolTip(tr("Missing topological reference — remove or pick a replacement"));
        }
        else {
            item->setData(Qt::ForegroundRole, QVariant());
            QFont f = item->font();
            f.setItalic(false);
            item->setFont(f);
            item->setToolTip(QString());
        }
    }
    if (removeMissingButton) {
        removeMissingButton->setVisible(missingCount > 0);
        if (missingCount > 0) {
            removeMissingButton->setText(tr("Remove Missing (%1)").arg(missingCount));
        }
    }
}

void TaskDressUpParameters::removeMissingReferences(QListWidget* parentList)
{
    if (!parentList || DressUpView.expired()) {
        return;
    }
    auto* pcDressUp = DressUpView->getObject<PartDesign::DressUp>();
    if (!pcDressUp) {
        return;
    }

    std::vector<std::string> refs = pcDressUp->Base.getSubValues();
    std::erase_if(refs, [](const std::string& sub) {
        return Data::hasMissingElement(sub.c_str());
    });

    {
        QSignalBlocker block(parentList);
        for (int i = parentList->count() - 1; i >= 0; --i) {
            if (QListWidgetItem* item = parentList->item(i)) {
                if (Data::hasMissingElement(item->text().toStdString().c_str())) {
                    delete parentList->takeItem(i);
                }
            }
        }
    }

    updateFeature(pcDressUp, refs);
    highlightMissingReferences(parentList);
}

std::vector<std::string> TaskDressUpParameters::collectTangentEdgeChain(
    const Part::TopoShape& topoShape,
    const std::string& seedEdgeName
) const
{
    std::vector<std::string> chain;
    if (topoShape.isNull() || !seedEdgeName.starts_with("Edge")) {
        return chain;
    }

    const TopoDS_Shape& shape = topoShape.getShape();
    TopTools_IndexedMapOfShape edgeMap;
    TopExp::MapShapes(shape, TopAbs_EDGE, edgeMap);

    TopTools_IndexedDataMapOfShapeListOfShape vtxToEdges;
    TopExp::MapShapesAndAncestors(shape, TopAbs_VERTEX, TopAbs_EDGE, vtxToEdges);

    TopTools_IndexedDataMapOfShapeListOfShape edgeToFaces;
    TopExp::MapShapesAndAncestors(shape, TopAbs_EDGE, TopAbs_FACE, edgeToFaces);

    const TopoDS_Shape seedShape = topoShape.getSubShape(seedEdgeName.c_str(), true);
    if (seedShape.IsNull() || seedShape.ShapeType() != TopAbs_EDGE) {
        return chain;
    }

    const int seedIdx = edgeMap.FindIndex(seedShape);
    if (seedIdx <= 0) {
        return chain;
    }

    auto isSharpEdge = [&](const TopoDS_Edge& edge) {
        if (BRep_Tool::Degenerated(edge) || !edgeToFaces.Contains(edge)) {
            return false;
        }
        const auto& faces = edgeToFaces.FindFromKey(edge);
        if (faces.Extent() != 2) {
            return false;
        }
        return BRep_Tool::Continuity(
                   edge,
                   TopoDS::Face(faces.First()),
                   TopoDS::Face(faces.Last())
               )
            == GeomAbs_C0;
    };

    auto tangentAtVertex = [](const TopoDS_Edge& edge, const TopoDS_Vertex& vtx, gp_Dir& outDir) {
        BRepAdaptor_Curve curve(edge);
        const gp_Pnt vp = BRep_Tool::Pnt(vtx);
        const gp_Pnt pFirst = curve.Value(curve.FirstParameter());
        const gp_Pnt pLast = curve.Value(curve.LastParameter());
        const double dFirst = vp.Distance(pFirst);
        const double dLast = vp.Distance(pLast);
        gp_Pnt p;
        gp_Vec d1;
        if (dFirst <= dLast) {
            curve.D1(curve.FirstParameter(), p, d1);
        }
        else {
            curve.D1(curve.LastParameter(), p, d1);
        }
        if (d1.Magnitude() < 1e-9) {
            return false;
        }
        outDir = gp_Dir(d1);
        return true;
    };

    constexpr double kCosTangentTol = 0.996194698;  // cos(5 degrees)
    std::set<int> visited;
    std::deque<int> queue;
    visited.insert(seedIdx);
    queue.push_back(seedIdx);

    while (!queue.empty()) {
        const int curIdx = queue.front();
        queue.pop_front();
        chain.push_back("Edge" + std::to_string(curIdx));

        const TopoDS_Edge curEdge = TopoDS::Edge(edgeMap.FindKey(curIdx));
        TopoDS_Vertex vFirst, vLast;
        TopExp::Vertices(curEdge, vFirst, vLast);

        for (const TopoDS_Vertex& vtx : {vFirst, vLast}) {
            if (vtx.IsNull() || !vtxToEdges.Contains(vtx)) {
                continue;
            }
            gp_Dir curTan;
            if (!tangentAtVertex(curEdge, vtx, curTan)) {
                continue;
            }
            const auto& adjEdges = vtxToEdges.FindFromKey(vtx);
            for (TopTools_ListIteratorOfListOfShape it(adjEdges); it.More(); it.Next()) {
                const TopoDS_Edge candEdge = TopoDS::Edge(it.Value());
                const int candIdx = edgeMap.FindIndex(candEdge);
                if (candIdx <= 0 || visited.contains(candIdx)) {
                    continue;
                }
                if (!isSharpEdge(candEdge)) {
                    continue;
                }
                gp_Dir candTan;
                if (!tangentAtVertex(candEdge, vtx, candTan)) {
                    continue;
                }
                if (std::abs(curTan.Dot(candTan)) >= kCosTangentTol) {
                    visited.insert(candIdx);
                    queue.push_back(candIdx);
                }
            }
        }
    }

    return chain;
}

bool TaskDressUpParameters::event(QEvent* event)
{
    if (event->type() == QEvent::ShortcutOverride) {
        QKeyEvent* kevent = static_cast<QKeyEvent*>(event);  // NOLINT
        if (deleteAction && Gui::QtTools::matches(kevent, deleteAction->shortcut())) {
            kevent->accept();
            return true;
        }
        if (addAllEdgesAction && Gui::QtTools::matches(kevent, addAllEdgesAction->shortcut())) {
            kevent->accept();
            return true;
        }
    }

    return TaskBox::event(event);
}

bool TaskDressUpParameters::eventFilter(QObject* watched, QEvent* event)
{
    if (event->type() == QEvent::KeyPress) {
        auto* listWidget = qobject_cast<QListWidget*>(watched);
        auto* keyEvent = static_cast<QKeyEvent*>(event);  // NOLINT
        if (listWidget) {
            const Qt::KeyboardModifiers ignoredModifiers = Qt::ShiftModifier | Qt::KeypadModifier;
            if ((keyEvent->modifiers() & ~ignoredModifiers) == Qt::NoModifier
                && (keyEvent->key() == Qt::Key_Down || keyEvent->key() == Qt::Key_Up)) {
                const int row = listWidget->currentRow();
                const int last = listWidget->count() - 1;
                if (row >= 0
                    && ((keyEvent->key() == Qt::Key_Down && row >= last)
                        || (keyEvent->key() == Qt::Key_Up && row <= 0))) {
                    keyEvent->accept();
                    return true;
                }
            }
        }
    }

    return TaskFeatureParameters::eventFilter(watched, event);
}

void TaskDressUpParameters::keyPressEvent(QKeyEvent* ke)
{
    if (deleteAction && deleteAction->isEnabled()
        && Gui::QtTools::matches(ke, deleteAction->shortcut())) {
        deleteAction->trigger();
        return;
    }
    if (addAllEdgesAction && addAllEdgesAction->isEnabled()
        && Gui::QtTools::matches(ke, addAllEdgesAction->shortcut())) {
        addAllEdgesAction->trigger();
        return;
    }

    TaskBox::keyPressEvent(ke);
}

const std::vector<std::string> TaskDressUpParameters::getReferences() const
{
    PartDesign::DressUp* pcDressUp = DressUpView->getObject<PartDesign::DressUp>();
    std::vector<std::string> result = pcDressUp->Base.getSubValues();
    return result;
}

// TODO: This code is identical with TaskTransformedParameters::removeItemFromListWidget()
void TaskDressUpParameters::removeItemFromListWidget(QListWidget* widget, const char* itemstr)
{
    QList<QListWidgetItem*> items = widget->findItems(QString::fromUtf8(itemstr), Qt::MatchExactly);
    if (!items.empty()) {
        for (auto item : items) {
            QListWidgetItem* it = widget->takeItem(widget->row(item));
            delete it;
        }
    }
}

void TaskDressUpParameters::hideOnError()
{
    App::DocumentObject* dressup = DressUpView->getObject();
    DressUpView->setErrorState(dressup->isError());
    updateSafetyNetBanner();
}

namespace
{

bool testDressUpEdgesOCCT(
    const TopoDS_Shape& baseShape,
    const TopTools_IndexedMapOfShape& edgeMap,
    const TopTools_IndexedDataMapOfShapeListOfShape& edgeToFaces,
    const std::vector<int>& edgeIndices,
    double size,
    bool isChamfer
)
{
    if (baseShape.IsNull() || edgeIndices.empty() || size <= 1e-4) {
        return false;
    }
    try {
        if (isChamfer) {
            BRepFilletAPI_MakeChamfer mkChamfer(baseShape);
            int added = 0;
            for (int idx : edgeIndices) {
                if (idx < 1 || idx > edgeMap.Extent()) {
                    continue;
                }
                const TopoDS_Edge& edge = TopoDS::Edge(edgeMap.FindKey(idx));
                if (edgeToFaces.Contains(edge) && !edgeToFaces.FindFromKey(edge).IsEmpty()) {
                    const TopoDS_Face& face = TopoDS::Face(edgeToFaces.FindFromKey(edge).First());
                    mkChamfer.Add(size, size, edge, face);
                    ++added;
                }
            }
            if (added == 0) {
                return false;
            }
            mkChamfer.Build();
            if (!mkChamfer.IsDone()) {
                return false;
            }
            const TopoDS_Shape res = mkChamfer.Shape();
            return !res.IsNull() && BRepCheck_Analyzer(res, false).IsValid();
        }
        else {
            BRepFilletAPI_MakeFillet mkFillet(baseShape);
            int added = 0;
            for (int idx : edgeIndices) {
                if (idx < 1 || idx > edgeMap.Extent()) {
                    continue;
                }
                mkFillet.Add(size, TopoDS::Edge(edgeMap.FindKey(idx)));
                ++added;
            }
            if (added == 0) {
                return false;
            }
            mkFillet.Build();
            if (!mkFillet.IsDone()) {
                return false;
            }
            const TopoDS_Shape res = mkFillet.Shape();
            return !res.IsNull() && BRepCheck_Analyzer(res, false).IsValid();
        }
    }
    catch (...) {
        return false;
    }
}

}  // namespace

TaskDressUpParameters::SafetyNetResult TaskDressUpParameters::probeDressUpSafetyNet(
    const TopoDS_Shape& baseShape,
    const std::vector<std::string>& edgeNames,
    double requestedSize,
    bool isChamfer
)
{
    SafetyNetResult result;
    result.requestedSize = requestedSize;
    if (baseShape.IsNull() || edgeNames.empty() || requestedSize <= 1e-4) {
        return result;
    }

    TopTools_IndexedMapOfShape edgeMap;
    TopExp::MapShapes(baseShape, TopAbs_EDGE, edgeMap);
    TopTools_IndexedDataMapOfShapeListOfShape edgeToFaces;
    if (isChamfer) {
        TopExp::MapShapesAndAncestors(baseShape, TopAbs_EDGE, TopAbs_FACE, edgeToFaces);
    }

    std::vector<int> edgeIndices;
    std::vector<std::string> validEdgeNames;
    for (const std::string& sub : edgeNames) {
        const auto dot = sub.rfind('.');
        const std::string leaf = (dot != std::string::npos) ? sub.substr(dot + 1) : sub;
        if (!leaf.starts_with("Edge")) {
            continue;
        }
        try {
            const int idx = std::stoi(leaf.substr(4));
            if (idx >= 1 && idx <= edgeMap.Extent()) {
                edgeIndices.push_back(idx);
                validEdgeNames.push_back(sub);
            }
        }
        catch (...) {
        }
    }
    if (edgeIndices.empty()) {
        return result;
    }

    if (testDressUpEdgesOCCT(baseShape, edgeMap, edgeToFaces, edgeIndices, requestedSize, isChamfer)) {
        result.failed = false;
        result.maxValidSize = requestedSize;
        return result;
    }

    result.failed = true;

    // Step 1: Isolate failing edge(s) for manageable selection sizes (<= 24 edges)
    if (edgeIndices.size() == 1) {
        result.failingEdges.push_back(validEdgeNames.front());
    }
    else if (edgeIndices.size() <= 24) {
        for (std::size_t i = 0; i < edgeIndices.size(); ++i) {
            if (!testDressUpEdgesOCCT(
                    baseShape,
                    edgeMap,
                    edgeToFaces,
                    {edgeIndices[i]},
                    requestedSize,
                    isChamfer
                )) {
                result.failingEdges.push_back(validEdgeNames[i]);
            }
        }
        // If every edge succeeds individually, check leave-one-out to spot conflicting pair
        if (result.failingEdges.empty() && edgeIndices.size() <= 12) {
            for (std::size_t i = 0; i < edgeIndices.size(); ++i) {
                std::vector<int> subset;
                subset.reserve(edgeIndices.size() - 1);
                for (std::size_t j = 0; j < edgeIndices.size(); ++j) {
                    if (j != i) {
                        subset.push_back(edgeIndices[j]);
                    }
                }
                if (testDressUpEdgesOCCT(
                        baseShape,
                        edgeMap,
                        edgeToFaces,
                        subset,
                        requestedSize,
                        isChamfer
                    )) {
                    result.failingEdges.push_back(validEdgeNames[i]);
                    break;
                }
            }
        }
    }

    // Step 2: Bounded binary search (<= 8 probes) for max valid radius/size across all selected edges
    double lo = 0.0;
    double hi = requestedSize;
    constexpr double kMinProbe = 0.05;
    if (testDressUpEdgesOCCT(baseShape, edgeMap, edgeToFaces, edgeIndices, kMinProbe, isChamfer)) {
        lo = kMinProbe;
        for (int iter = 0; iter < 8; ++iter) {
            const double mid = 0.5 * (lo + hi);
            if (testDressUpEdgesOCCT(baseShape, edgeMap, edgeToFaces, edgeIndices, mid, isChamfer)) {
                lo = mid;
            }
            else {
                hi = mid;
            }
        }
        // Round down slightly (2% safety margin) to 0.05 mm precision so OCCT succeeds reliably
        const double safe = std::floor((lo * 0.98) * 20.0) / 20.0;
        result.maxValidSize = std::max(kMinProbe, safe);
    }

    return result;
}

void TaskDressUpParameters::updateSafetyNetBanner()
{
    if (!safetyNetBanner || DressUpView.expired()) {
        return;
    }

    auto* dressup = DressUpView->getObject<PartDesign::DressUp>();
    if (!dressup || !dressup->isError()) {
        safetyNetBanner->hide();
        lastSuggestedMaxSize = 0.0;
        lastFailingEdges.clear();
        clearFailingEdgeOverlay();
        if (trackedListWidget) {
            highlightMissingReferences(trackedListWidget);
        }
        return;
    }

    bool isChamfer = false;
    double reqSize = 0.0;
    if (auto* fillet = dynamic_cast<PartDesign::Fillet*>(dressup)) {
        isChamfer = false;
        reqSize = fillet->Radius.getValue();
    }
    else if (auto* chamfer = dynamic_cast<PartDesign::Chamfer*>(dressup)) {
        isChamfer = true;
        reqSize = chamfer->Size.getValue();
    }
    else {
        safetyNetBanner->hide();
        clearFailingEdgeOverlay();
        return;
    }

    Part::Feature* baseFeat = getBase();
    if (!baseFeat) {
        safetyNetBanner->hide();
        clearFailingEdgeOverlay();
        return;
    }

    const TopoDS_Shape baseShape = baseFeat->Shape.getValue();
    const std::vector<std::string> refs = dressup->Base.getSubValues();
    const SafetyNetResult probe = probeDressUpSafetyNet(baseShape, refs, reqSize, isChamfer);
    if (!probe.failed) {
        safetyNetBanner->hide();
        clearFailingEdgeOverlay();
        return;
    }

    lastSuggestedMaxSize = probe.maxValidSize;
    lastFailingEdges = probe.failingEdges;

    const QString kind = isChamfer ? tr("Chamfer") : tr("Radius");
    QString edgeDesc;
    if (!probe.failingEdges.empty()) {
        edgeDesc = QString::fromStdString(probe.failingEdges.front());
        if (probe.failingEdges.size() > 1) {
            edgeDesc += tr(" (+%1 more)").arg(probe.failingEdges.size() - 1);
        }
    }

    QString msg;
    if (!edgeDesc.isEmpty() && probe.maxValidSize > 0.0) {
        msg = tr("%1 %2 mm fails on %3 (max %4 mm)")
                  .arg(kind)
                  .arg(reqSize, 0, 'f', 2)
                  .arg(edgeDesc)
                  .arg(probe.maxValidSize, 0, 'f', 2);
    }
    else if (probe.maxValidSize > 0.0) {
        msg = tr("%1 %2 mm exceeds geometry limit (max %3 mm)")
                  .arg(kind)
                  .arg(reqSize, 0, 'f', 2)
                  .arg(probe.maxValidSize, 0, 'f', 2);
    }
    else if (!edgeDesc.isEmpty()) {
        msg = tr("%1 %2 mm failed on %3").arg(kind).arg(reqSize, 0, 'f', 2).arg(edgeDesc);
    }
    else {
        msg = tr("%1 %2 mm could not be built on the selected edges")
                  .arg(kind)
                  .arg(reqSize, 0, 'f', 2);
    }

    safetyNetLabel->setText(msg);
    safetyNetUseMaxBtn->setVisible(probe.maxValidSize > 0.0);
    if (probe.maxValidSize > 0.0) {
        safetyNetUseMaxBtn->setText(tr("Use %1 mm").arg(probe.maxValidSize, 0, 'f', 2));
    }
    const bool canDrop = !probe.failingEdges.empty() && refs.size() > probe.failingEdges.size();
    safetyNetDropBtn->setVisible(canDrop);
    if (canDrop) {
        safetyNetDropBtn->setText(
            tr("Drop %1").arg(QString::fromStdString(probe.failingEdges.front()))
        );
    }
    safetyNetBanner->show();

    // Highlight failing edges in list widget and 3D scene
    if (trackedListWidget) {
        const std::set<std::string> failSet(probe.failingEdges.begin(), probe.failingEdges.end());
        for (int i = 0; i < trackedListWidget->count(); ++i) {
            if (QListWidgetItem* item = trackedListWidget->item(i)) {
                if (failSet.contains(item->text().toStdString())) {
                    item->setForeground(QColor(220, 38, 38));
                    item->setBackground(QColor(254, 226, 226));
                    item->setToolTip(tr("Failing edge at requested size"));
                }
                else {
                    item->setData(Qt::BackgroundRole, QVariant());
                }
            }
        }
    }

    highlightFailingEdgesIn3D(baseShape, probe.failingEdges);
}

void TaskDressUpParameters::highlightFailingEdgesIn3D(
    const TopoDS_Shape& baseShape,
    const std::vector<std::string>& failingEdges
)
{
    clearFailingEdgeOverlay();
    if (baseShape.IsNull() || failingEdges.empty()) {
        return;
    }

    auto* view = qobject_cast<Gui::View3DInventor*>(Gui::getMainWindow()->activeWindow());
    if (!view || !view->getViewer()) {
        return;
    }
    auto* sceneRoot = dynamic_cast<SoGroup*>(view->getViewer()->getSceneGraph());
    if (!sceneRoot) {
        return;
    }

    TopTools_IndexedMapOfShape edgeMap;
    TopExp::MapShapes(baseShape, TopAbs_EDGE, edgeMap);

    std::vector<SbVec3f> pts;
    std::vector<int32_t> counts;
    for (const std::string& sub : failingEdges) {
        const auto dot = sub.rfind('.');
        const std::string leaf = (dot != std::string::npos) ? sub.substr(dot + 1) : sub;
        if (!leaf.starts_with("Edge")) {
            continue;
        }
        int idx = 0;
        try {
            idx = std::stoi(leaf.substr(4));
        }
        catch (...) {
            continue;
        }
        if (idx < 1 || idx > edgeMap.Extent()) {
            continue;
        }
        BRepAdaptor_Curve curve(TopoDS::Edge(edgeMap.FindKey(idx)));
        const double u0 = curve.FirstParameter();
        const double u1 = curve.LastParameter();
        if (!std::isfinite(u0) || !std::isfinite(u1) || u1 <= u0) {
            continue;
        }
        constexpr int kSteps = 24;
        for (int s = 0; s <= kSteps; ++s) {
            const double u = u0 + (u1 - u0) * static_cast<double>(s) / static_cast<double>(kSteps);
            const gp_Pnt p = curve.Value(u);
            pts.emplace_back(
                static_cast<float>(p.X()),
                static_cast<float>(p.Y()),
                static_cast<float>(p.Z())
            );
        }
        counts.push_back(kSteps + 1);
    }

    if (pts.empty() || counts.empty()) {
        return;
    }

    failingEdgeOverlay = new SoSeparator();
    failingEdgeOverlay->ref();
    auto* anno = new SoAnnotation();
    auto* light = new SoLightModel();
    light->model.setValue(SoLightModel::BASE_COLOR);
    anno->addChild(light);
    auto* style = new SoDrawStyle();
    style->lineWidth.setValue(5.0f);
    anno->addChild(style);
    auto* mat = new SoMaterial();
    mat->diffuseColor.setValue(SbColor(0.95f, 0.12f, 0.12f));
    anno->addChild(mat);
    auto* coords = new SoCoordinate3();
    coords->point.setValues(0, static_cast<int>(pts.size()), pts.data());
    anno->addChild(coords);
    auto* lines = new SoLineSet();
    lines->numVertices.setValues(0, static_cast<int>(counts.size()), counts.data());
    anno->addChild(lines);
    failingEdgeOverlay->addChild(anno);

    failingEdgeHost = sceneRoot;
    failingEdgeHost->ref();
    failingEdgeHost->addChild(failingEdgeOverlay);
}

void TaskDressUpParameters::clearFailingEdgeOverlay()
{
    if (failingEdgeHost && failingEdgeOverlay
        && failingEdgeHost->findChild(failingEdgeOverlay) >= 0) {
        failingEdgeHost->removeChild(failingEdgeOverlay);
    }
    if (failingEdgeHost) {
        failingEdgeHost->unref();
        failingEdgeHost = nullptr;
    }
    if (failingEdgeOverlay) {
        failingEdgeOverlay->unref();
        failingEdgeOverlay = nullptr;
    }
}

void TaskDressUpParameters::dropFailingEdges()
{
    if (DressUpView.expired() || lastFailingEdges.empty()) {
        return;
    }
    auto* pcDressUp = DressUpView->getObject<PartDesign::DressUp>();
    if (!pcDressUp) {
        return;
    }

    const std::set<std::string> failSet(lastFailingEdges.begin(), lastFailingEdges.end());
    std::vector<std::string> refs = pcDressUp->Base.getSubValues();
    std::erase_if(refs, [&](const std::string& r) { return failSet.contains(r); });
    if (refs.empty()) {
        return;
    }

    if (trackedListWidget) {
        QSignalBlocker block(trackedListWidget);
        for (int i = trackedListWidget->count() - 1; i >= 0; --i) {
            if (QListWidgetItem* item = trackedListWidget->item(i)) {
                if (failSet.contains(item->text().toStdString())) {
                    delete trackedListWidget->takeItem(i);
                }
            }
        }
    }

    updateFeature(pcDressUp, refs);
}

ViewProviderDressUp* TaskDressUpParameters::getDressUpView() const
{
    return DressUpView.expired() ? nullptr : DressUpView.get();
}

Part::Feature* TaskDressUpParameters::getBase() const
{
    if (ViewProviderDressUp* vp = getDressUpView()) {
        auto dressUp = vp->getObject<PartDesign::DressUp>();
        // Unlikely but this may throw an exception in case we are started to edit an object which
        // base feature was deleted. This exception will be likely unhandled inside the dialog and
        // pass upper. But an error message inside the report view is better than a SEGFAULT.
        // Generally this situation should be prevented in ViewProviderDressUp::setEdit()
        return dressUp->getBaseObject();
    }

    return nullptr;
}

void TaskDressUpParameters::setSelectionMode(selectionModes mode)
{
    if (DressUpView.expired()) {
        return;
    }

    selectionMode = mode;
    setButtons(mode);

    if (mode == none) {
        // remove any highlights and selections
        DressUpView->highlightReferences(false);

        if (previouslyShownViewProvider != nullptr) {
            // restore the previously shown view provider
            previouslyShownViewProvider->show();
            previouslyShownViewProvider = nullptr;
        }
    }
    else {
        DressUpView->highlightReferences(true);

        // selection must come from the previous feature, we also need to remember the currently
        // shown so we can restore it later
        previouslyShownViewProvider = DressUpView->getBodyViewProvider()->getShownViewProvider();
        DressUpView->showPreviousFeature(true);
    }
    setSelectionGate();
    Gui::Selection().clearSelection();
}
void TaskDressUpParameters::setSelectionGate()
{
    if (selectionMode == none) {
        Gui::Selection().rmvSelectionGate();
    }
    else {
        AllowSelectionFlags allow;
        allow.setFlag(AllowSelection::SOLID, allowSolids);
        allow.setFlag(AllowSelection::EDGE, allowEdges);
        allow.setFlag(AllowSelection::FACE, allowFaces);
        Gui::Selection().addSelectionGate(new ReferenceSelection(this->getBase(), allow));
    }
}

//**************************************************************************
//**************************************************************************
// TaskDialog
//++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++

TaskDlgDressUpParameters::TaskDlgDressUpParameters(ViewProviderDressUp* DressUpView)
    : TaskDlgFeatureParameters(DressUpView)
    , parameter(nullptr)
{
    assert(DressUpView);
    auto pcDressUp = DressUpView->getObject<PartDesign::DressUp>();
    auto base = pcDressUp->Base.getValue();
    std::vector<std::string> newSubList;
    bool changed = false;
    auto& shadowSubs = pcDressUp->Base.getShadowSubs();
    for (auto& shadowSub : shadowSubs) {
        auto displayName = shadowSub.oldName;
        // If there is a missing tag on the shadow sub, take a guess at a new name.
        if (boost::starts_with(shadowSub.oldName, Data::MISSING_PREFIX)) {
            Part::Feature::guessNewLink(displayName, base, shadowSub.newName.c_str());
            changed = true;
        }
        newSubList.emplace_back(displayName);
    }
    if (changed) {
        pcDressUp->Base.setValue(base, newSubList);
        pcDressUp->recomputeFeature(false);
    }
}

TaskDlgDressUpParameters::~TaskDlgDressUpParameters() = default;

//==== calls from the TaskView ===============================================================

bool TaskDlgDressUpParameters::accept()
{
    getViewObject<ViewProviderDressUp>()->highlightReferences(false);
    std::vector<std::string> refs = parameter->getReferences();
    std::stringstream str;
    str << Gui::Command::getObjectCmd(getObject()) << ".Base = ("
        << Gui::Command::getObjectCmd(parameter->getBase()) << ",[";
    for (const auto& ref : refs) {
        str << "\"" << ref << "\",";
    }
    str << "])";
    Gui::Command::runCommand(Gui::Command::Doc, str.str().c_str());
    return TaskDlgFeatureParameters::accept();
}

bool TaskDlgDressUpParameters::reject()
{
    getViewObject<ViewProviderDressUp>()->highlightReferences(false);
    return TaskDlgFeatureParameters::reject();
}

#include "moc_TaskDressUpParameters.cpp"
