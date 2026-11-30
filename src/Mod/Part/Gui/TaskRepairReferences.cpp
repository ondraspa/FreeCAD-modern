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
#include <cmath>
#include <cstring>
#include <limits>
#include <map>
#include <string>
#include <utility>
#include <vector>

#include <Bnd_Box.hxx>
#include <BRepAdaptor_Curve.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRepBndLib.hxx>
#include <BRepGProp.hxx>
#include <BRepMesh_IncrementalMesh.hxx>
#include <BRep_Tool.hxx>
#include <GProp_GProps.hxx>
#include <Poly_Triangulation.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopLoc_Location.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopoDS.hxx>
#include <gp_Pln.hxx>

#include <Inventor/nodes/SoCoordinate3.h>
#include <Inventor/nodes/SoDrawStyle.h>
#include <Inventor/nodes/SoIndexedFaceSet.h>
#include <Inventor/nodes/SoLineSet.h>
#include <Inventor/nodes/SoMaterial.h>
#include <Inventor/nodes/SoPointSet.h>
#include <Inventor/nodes/SoSeparator.h>
#include <Inventor/nodes/SoTransform.h>

#include <QCheckBox>
#include <QHBoxLayout>
#include <QHeaderView>
#include <QLabel>
#include <QPushButton>
#include <QTreeWidget>
#include <QVBoxLayout>

#include <App/Document.h>
#include <App/DocumentObject.h>
#include <App/ElementNamingUtils.h>
#include <App/GeoFeature.h>
#include <App/PropertyLinks.h>
#include <Base/Placement.h>
#include <Gui/Application.h>
#include <Gui/BitmapFactory.h>
#include <Gui/Command.h>
#include <Gui/Control.h>
#include <Gui/Document.h>
#include <Gui/Selection/Selection.h>
#include <Gui/View3DInventor.h>
#include <Gui/View3DInventorViewer.h>
#include <Mod/Part/App/PartFeature.h>

#include "TaskRepairReferences.h"

namespace PartGui
{

namespace
{

bool subHasMissing(const std::string& sub, std::string& missingTail)
{
    if (sub.empty()) {
        return false;
    }
    if (Data::hasMissingElement(sub.c_str())) {
        const char* elt = Data::findElementName(sub.c_str());
        missingTail = (elt && elt[0]) ? std::string(elt) : sub;
        return true;
    }
    return false;
}

std::string replaceTailElement(const std::string& existingFullSub, const std::string& newElement)
{
    const auto dot = existingFullSub.rfind('.');
    if (dot == std::string::npos) {
        return newElement;
    }
    return existingFullSub.substr(0, dot + 1) + newElement;
}

Part::Feature* resolveTargetPartFeature(App::DocumentObject* targetObj, const std::string& fullSub)
{
    if (!targetObj) {
        return nullptr;
    }
    if (!fullSub.empty()) {
        const auto dot = fullSub.rfind('.');
        if (dot != std::string::npos) {
            const std::string objPath = fullSub.substr(0, dot + 1);
            if (App::DocumentObject* subObj = targetObj->getSubObject(objPath.c_str())) {
                if (auto* linked = subObj->getLinkedObject(true)) {
                    if (auto* partFeat = freecad_cast<Part::Feature*>(linked)) {
                        return partFeat;
                    }
                }
            }
        }
    }
    if (auto* linked = targetObj->getLinkedObject(true)) {
        if (auto* partFeat = freecad_cast<Part::Feature*>(linked)) {
            return partFeat;
        }
    }
    return freecad_cast<Part::Feature*>(targetObj);
}

TopAbs_ShapeEnum expectedShapeTypeForName(const std::string& eltName)
{
    std::string clean = eltName;
    const std::string prefix(Data::MISSING_PREFIX);
    if (!prefix.empty() && clean.starts_with(prefix)) {
        clean.erase(0, prefix.size());
    }
    if (clean.find("Face") != std::string::npos) {
        return TopAbs_FACE;
    }
    if (clean.find("Edge") != std::string::npos) {
        return TopAbs_EDGE;
    }
    if (clean.find("Vertex") != std::string::npos) {
        return TopAbs_VERTEX;
    }
    return TopAbs_SHAPE;
}

bool shapeCenterPoint(const TopoDS_Shape& shape, gp_Pnt& center)
{
    if (shape.IsNull()) {
        return false;
    }
    if (shape.ShapeType() == TopAbs_VERTEX) {
        center = BRep_Tool::Pnt(TopoDS::Vertex(shape));
        return true;
    }
    GProp_GProps props;
    if (shape.ShapeType() == TopAbs_EDGE) {
        BRepGProp::LinearProperties(shape, props);
        center = props.CentreOfMass();
        return true;
    }
    if (shape.ShapeType() == TopAbs_FACE) {
        BRepGProp::SurfaceProperties(shape, props);
        center = props.CentreOfMass();
        return true;
    }
    Bnd_Box box;
    BRepBndLib::Add(shape, box);
    if (box.IsVoid()) {
        return false;
    }
    double xmin {}, ymin {}, zmin {}, xmax {}, ymax {}, zmax {};
    box.Get(xmin, ymin, zmin, xmax, ymax, zmax);
    center = gp_Pnt(0.5 * (xmin + xmax), 0.5 * (ymin + ymax), 0.5 * (zmin + zmax));
    return true;
}

SoSeparator* buildGhostNode(const Part::TopoShape& ghostShape, const Base::Placement& globalPlc)
{
    if (ghostShape.isNull()) {
        return nullptr;
    }

    auto* root = new SoSeparator;

    auto* xform = new SoTransform;
    const Base::Vector3d& pos = globalPlc.getPosition();
    const Base::Rotation& rot = globalPlc.getRotation();
    Base::Vector3d axis;
    double angle = 0.0;
    rot.getValue(axis, angle);
    xform->translation.setValue(
        static_cast<float>(pos.x),
        static_cast<float>(pos.y),
        static_cast<float>(pos.z)
    );
    if (angle != 0.0) {
        xform->rotation.setValue(
            SbVec3f(
                static_cast<float>(axis.x),
                static_cast<float>(axis.y),
                static_cast<float>(axis.z)
            ),
            static_cast<float>(angle)
        );
    }
    root->addChild(xform);

    auto* mat = new SoMaterial;
    mat->diffuseColor.setValue(0.95f, 0.22f, 0.12f);
    mat->emissiveColor.setValue(0.55f, 0.08f, 0.04f);
    mat->transparency.setValue(0.35f);
    root->addChild(mat);

    const TopoDS_Shape& ds = ghostShape.getShape();
    const TopAbs_ShapeEnum stype = ds.ShapeType();

    if (stype == TopAbs_FACE) {
        TopoDS_Face face = TopoDS::Face(ds);
        BRepMesh_IncrementalMesh mesher(face, 0.25);
        TopLoc_Location loc;
        Handle(Poly_Triangulation) tri = BRep_Tool::Triangulation(face, loc);
        if (!tri.IsNull() && tri->NbNodes() > 0 && tri->NbTriangles() > 0) {
            const gp_Trsf trsf = loc.Transformation();
            auto* coords = new SoCoordinate3;
            coords->point.setNum(tri->NbNodes());
            for (int i = 1; i <= tri->NbNodes(); ++i) {
                gp_Pnt p = tri->Node(i).Transformed(trsf);
                coords->point.set1Value(
                    i - 1,
                    static_cast<float>(p.X()),
                    static_cast<float>(p.Y()),
                    static_cast<float>(p.Z())
                );
            }
            root->addChild(coords);

            auto* faceSet = new SoIndexedFaceSet;
            std::vector<int32_t> indices;
            indices.reserve(static_cast<std::size_t>(tri->NbTriangles()) * 4);
            for (int t = 1; t <= tri->NbTriangles(); ++t) {
                int n1 {}, n2 {}, n3 {};
                tri->Triangle(t).Get(n1, n2, n3);
                indices.push_back(n1 - 1);
                indices.push_back(n2 - 1);
                indices.push_back(n3 - 1);
                indices.push_back(-1);
            }
            faceSet->coordIndex.setValues(0, static_cast<int>(indices.size()), indices.data());
            root->addChild(faceSet);
        }
    }
    else if (stype == TopAbs_EDGE) {
        auto* style = new SoDrawStyle;
        style->lineWidth = 4.5f;
        root->addChild(style);

        BRepAdaptor_Curve curve(TopoDS::Edge(ds));
        const double u0 = curve.FirstParameter();
        const double u1 = curve.LastParameter();
        constexpr int kSteps = 24;
        auto* coords = new SoCoordinate3;
        coords->point.setNum(kSteps + 1);
        for (int i = 0; i <= kSteps; ++i) {
            const double u = u0 + (u1 - u0) * (static_cast<double>(i) / kSteps);
            const gp_Pnt p = curve.Value(u);
            coords->point.set1Value(
                i,
                static_cast<float>(p.X()),
                static_cast<float>(p.Y()),
                static_cast<float>(p.Z())
            );
        }
        root->addChild(coords);

        auto* lineSet = new SoLineSet;
        lineSet->numVertices.setValue(kSteps + 1);
        root->addChild(lineSet);
    }
    else if (stype == TopAbs_VERTEX) {
        auto* style = new SoDrawStyle;
        style->pointSize = 10.0f;
        root->addChild(style);

        const gp_Pnt p = BRep_Tool::Pnt(TopoDS::Vertex(ds));
        auto* coords = new SoCoordinate3;
        coords->point.set1Value(
            0,
            static_cast<float>(p.X()),
            static_cast<float>(p.Y()),
            static_cast<float>(p.Z())
        );
        root->addChild(coords);
        root->addChild(new SoPointSet);
    }

    return root;
}

}  // namespace

std::vector<ReferenceIssue> ReferenceRepairUtils::collectIssues(App::Document* doc)
{
    std::vector<ReferenceIssue> issues;
    if (!doc) {
        return issues;
    }

    const std::vector<App::DocumentObject*> objects = doc->getObjects();
    for (App::DocumentObject* obj : objects) {
        if (!obj) {
            continue;
        }
        bool objectHasMissingSub = false;

        std::map<std::string, App::Property*> propMap;
        obj->getPropertyMap(propMap);

        for (const auto& [propName, prop] : propMap) {
            if (!prop) {
                continue;
            }
            if (auto* linkSub = freecad_cast<App::PropertyLinkSub*>(prop)) {
                App::DocumentObject* target = linkSub->getValue();
                const auto subs = linkSub->getSubValues(false);
                for (std::size_t i = 0; i < subs.size(); ++i) {
                    std::string tail;
                    if (subHasMissing(subs[i], tail)) {
                        objectHasMissingSub = true;
                        issues.push_back(ReferenceIssue {
                            .owner = obj,
                            .propertyName = propName,
                            .targetObj = target,
                            .fullSub = subs[i],
                            .missingElement = tail,
                            .entryIndex = static_cast<int>(i),
                            .isMissingSub = true,
                            .statusMessage = obj->getStatusString(),
                        });
                    }
                }
            }
            else if (auto* linkSubList = freecad_cast<App::PropertyLinkSubList*>(prop)) {
                const auto& targets = linkSubList->getValues();
                const auto subs = linkSubList->getSubValues(false);
                const std::size_t count = std::min(targets.size(), subs.size());
                for (std::size_t i = 0; i < count; ++i) {
                    std::string tail;
                    if (subHasMissing(subs[i], tail)) {
                        objectHasMissingSub = true;
                        issues.push_back(ReferenceIssue {
                            .owner = obj,
                            .propertyName = propName,
                            .targetObj = targets[i],
                            .fullSub = subs[i],
                            .missingElement = tail,
                            .entryIndex = static_cast<int>(i),
                            .isMissingSub = true,
                            .statusMessage = obj->getStatusString(),
                        });
                    }
                }
            }
            else if (auto* xLinkSub = freecad_cast<App::PropertyXLinkSub*>(prop)) {
                App::DocumentObject* target = xLinkSub->getValue();
                const auto subs = xLinkSub->getSubValues(false);
                for (std::size_t i = 0; i < subs.size(); ++i) {
                    std::string tail;
                    if (subHasMissing(subs[i], tail)) {
                        objectHasMissingSub = true;
                        issues.push_back(ReferenceIssue {
                            .owner = obj,
                            .propertyName = propName,
                            .targetObj = target,
                            .fullSub = subs[i],
                            .missingElement = tail,
                            .entryIndex = static_cast<int>(i),
                            .isMissingSub = true,
                            .statusMessage = obj->getStatusString(),
                        });
                    }
                }
            }
            else if (auto* xLinkSubList = freecad_cast<App::PropertyXLinkSubList*>(prop)) {
                int entryIdx = 0;
                for (const auto& xsub : xLinkSubList->getSubListValues()) {
                    App::DocumentObject* target = xsub.getValue();
                    const auto subs = xsub.getSubValues(false);
                    for (std::size_t i = 0; i < subs.size(); ++i) {
                        std::string tail;
                        if (subHasMissing(subs[i], tail)) {
                            objectHasMissingSub = true;
                            issues.push_back(ReferenceIssue {
                                .owner = obj,
                                .propertyName = propName,
                                .targetObj = target,
                                .fullSub = subs[i],
                                .missingElement = tail,
                                .entryIndex = entryIdx,
                                .isMissingSub = true,
                                .statusMessage = obj->getStatusString(),
                            });
                        }
                    }
                    ++entryIdx;
                }
            }
        }

        if (obj->isError() && !objectHasMissingSub) {
            issues.push_back(ReferenceIssue {
                .owner = obj,
                .propertyName = {},
                .targetObj = nullptr,
                .fullSub = {},
                .missingElement = {},
                .entryIndex = -1,
                .isMissingSub = false,
                .statusMessage = obj->getStatusString(),
            });
        }
    }

    return issues;
}

bool ReferenceRepairUtils::replaceMissingReference(
    const ReferenceIssue& issue,
    App::DocumentObject* newTarget,
    const std::string& newSubElement
)
{
    if (!issue.owner || !issue.isMissingSub || issue.propertyName.empty()) {
        return false;
    }

    App::Property* prop = issue.owner->getPropertyByName(issue.propertyName.c_str());
    if (!prop) {
        return false;
    }

    if (auto* linkSub = freecad_cast<App::PropertyLinkSub*>(prop)) {
        auto subs = linkSub->getSubValues(false);
        if (issue.entryIndex < 0 || static_cast<std::size_t>(issue.entryIndex) >= subs.size()) {
            return false;
        }
        App::DocumentObject* target = newTarget ? newTarget : linkSub->getValue();
        subs[static_cast<std::size_t>(issue.entryIndex)]
            = replaceTailElement(subs[static_cast<std::size_t>(issue.entryIndex)], newSubElement);
        linkSub->setValue(target, std::move(subs));
        return true;
    }

    if (auto* linkSubList = freecad_cast<App::PropertyLinkSubList*>(prop)) {
        auto targets = linkSubList->getValues();
        auto subs = linkSubList->getSubValues(false);
        if (issue.entryIndex < 0 || static_cast<std::size_t>(issue.entryIndex) >= subs.size()
            || static_cast<std::size_t>(issue.entryIndex) >= targets.size()) {
            return false;
        }
        if (newTarget) {
            targets[static_cast<std::size_t>(issue.entryIndex)] = newTarget;
        }
        subs[static_cast<std::size_t>(issue.entryIndex)]
            = replaceTailElement(subs[static_cast<std::size_t>(issue.entryIndex)], newSubElement);
        linkSubList->setValues(targets, subs);
        return true;
    }

    if (auto* xLinkSub = freecad_cast<App::PropertyXLinkSub*>(prop)) {
        auto subs = xLinkSub->getSubValues(false);
        if (issue.entryIndex < 0 || static_cast<std::size_t>(issue.entryIndex) >= subs.size()) {
            return false;
        }
        App::DocumentObject* target = newTarget ? newTarget : xLinkSub->getValue();
        subs[static_cast<std::size_t>(issue.entryIndex)]
            = replaceTailElement(subs[static_cast<std::size_t>(issue.entryIndex)], newSubElement);
        xLinkSub->setValue(target, std::move(subs));
        return true;
    }

    if (auto* xLinkSubList = freecad_cast<App::PropertyXLinkSubList*>(prop)) {
        if (issue.entryIndex < 0 || issue.entryIndex >= xLinkSubList->getSize()) {
            return false;
        }
        auto it = xLinkSubList->getSubListValues().begin();
        std::advance(it, issue.entryIndex);
        auto subs = it->getSubValues(false);
        for (auto& s : subs) {
            if (Data::hasMissingElement(s.c_str())) {
                s = replaceTailElement(s, newSubElement);
                break;
            }
        }
        xLinkSubList->set1Value(issue.entryIndex, newTarget ? newTarget : it->getValue(), subs);
        return true;
    }

    return false;
}

bool ReferenceRepairUtils::removeMissingReference(const ReferenceIssue& issue)
{
    if (!issue.owner || !issue.isMissingSub || issue.propertyName.empty()) {
        return false;
    }

    App::Property* prop = issue.owner->getPropertyByName(issue.propertyName.c_str());
    if (!prop) {
        return false;
    }

    if (auto* linkSub = freecad_cast<App::PropertyLinkSub*>(prop)) {
        auto subs = linkSub->getSubValues(false);
        if (issue.entryIndex < 0 || static_cast<std::size_t>(issue.entryIndex) >= subs.size()) {
            return false;
        }
        subs.erase(subs.begin() + issue.entryIndex);
        linkSub->setValue(linkSub->getValue(), std::move(subs));
        return true;
    }

    if (auto* linkSubList = freecad_cast<App::PropertyLinkSubList*>(prop)) {
        auto targets = linkSubList->getValues();
        auto subs = linkSubList->getSubValues(false);
        if (issue.entryIndex < 0 || static_cast<std::size_t>(issue.entryIndex) >= subs.size()
            || static_cast<std::size_t>(issue.entryIndex) >= targets.size()) {
            return false;
        }
        targets.erase(targets.begin() + issue.entryIndex);
        subs.erase(subs.begin() + issue.entryIndex);
        linkSubList->setValues(targets, subs);
        return true;
    }

    return false;
}

SuggestedMatch ReferenceRepairUtils::suggestClosestElement(const ReferenceIssue& issue)
{
    SuggestedMatch best;
    if (!issue.isMissingSub || !issue.targetObj) {
        return best;
    }

    Part::Feature* partFeat = resolveTargetPartFeature(issue.targetObj, issue.fullSub);
    if (!partFeat) {
        return best;
    }

    const Part::TopoShape ghost = partFeat->getCachedElementShape(issue.missingElement.c_str());
    const Part::TopoShape current = partFeat->Shape.getShape();
    if (ghost.isNull() || current.isNull()) {
        return best;
    }

    gp_Pnt oldCenter;
    if (!shapeCenterPoint(ghost.getShape(), oldCenter)) {
        return best;
    }

    const TopAbs_ShapeEnum targetType = ghost.getShape().ShapeType();
    TopTools_IndexedMapOfShape subMap;
    TopExp::MapShapes(current.getShape(), targetType, subMap);

    double bestScore = std::numeric_limits<double>::max();
    int bestIdx = 0;
    double bestDist = 0.0;

    bool hasOldNormal = false;
    gp_Dir oldNormal;
    if (targetType == TopAbs_FACE) {
        BRepAdaptor_Surface surf(TopoDS::Face(ghost.getShape()), true);
        if (surf.GetType() == GeomAbs_Plane) {
            oldNormal = surf.Plane().Axis().Direction();
            if (ghost.getShape().Orientation() == TopAbs_REVERSED) {
                oldNormal.Reverse();
            }
            hasOldNormal = true;
        }
    }

    for (int i = 1; i <= subMap.Extent(); ++i) {
        const TopoDS_Shape& cand = subMap.FindKey(i);
        gp_Pnt candCenter;
        if (!shapeCenterPoint(cand, candCenter)) {
            continue;
        }
        const double dist = oldCenter.Distance(candCenter);
        double score = dist;

        if (hasOldNormal && targetType == TopAbs_FACE) {
            BRepAdaptor_Surface candSurf(TopoDS::Face(cand), true);
            if (candSurf.GetType() == GeomAbs_Plane) {
                gp_Dir candNorm = candSurf.Plane().Axis().Direction();
                if (cand.Orientation() == TopAbs_REVERSED) {
                    candNorm.Reverse();
                }
                const double alignPenalty = (1.0 - oldNormal.Dot(candNorm)) * 25.0;
                score += alignPenalty;
            }
            else {
                score += 50.0;
            }
        }

        if (score < bestScore) {
            bestScore = score;
            bestIdx = i;
            bestDist = dist;
        }
    }

    if (bestIdx > 0) {
        const char* prefix = targetType == TopAbs_FACE   ? "Face"
            : targetType == TopAbs_EDGE                  ? "Edge"
            : targetType == TopAbs_VERTEX                ? "Vertex"
                                                         : "";
        if (prefix[0]) {
            best.elementName = std::string(prefix) + std::to_string(bestIdx);
            best.distanceMm = bestDist;
            best.valid = true;
        }
    }

    return best;
}

TaskRepairReferences::TaskRepairReferences(App::Document* doc, QWidget* parent)
    : Gui::TaskView::TaskBox(
          Gui::BitmapFactory().pixmap("Part_RepairReferences"),
          tr("What's Wrong?"),
          true,
          parent
      )
    , m_doc(doc)
{
    auto* container = new QWidget(this);
    container->setMinimumWidth(0);
    auto* layout = new QVBoxLayout(container);
    layout->setContentsMargins(2, 4, 2, 4);
    layout->setSpacing(6);

    m_summaryLabel = new QLabel(container);
    m_summaryLabel->setWordWrap(true);
    m_summaryLabel->setMinimumWidth(0);
    layout->addWidget(m_summaryLabel);

    m_issueTree = new QTreeWidget(container);
    m_issueTree->setColumnCount(3);
    m_issueTree->setHeaderLabels({tr("Feature"), tr("Reference"), tr("Issue")});
    m_issueTree->setRootIsDecorated(false);
    m_issueTree->setAlternatingRowColors(true);
    m_issueTree->setSelectionMode(QAbstractItemView::SingleSelection);
    m_issueTree->setTextElideMode(Qt::ElideMiddle);
    m_issueTree->setMinimumWidth(0);
    m_issueTree->header()->setSectionResizeMode(0, QHeaderView::Interactive);
    m_issueTree->header()->setSectionResizeMode(1, QHeaderView::Interactive);
    m_issueTree->header()->setSectionResizeMode(2, QHeaderView::Stretch);
    m_issueTree->header()->setStretchLastSection(true);
    m_issueTree->setMinimumHeight(170);
    connect(
        m_issueTree,
        &QTreeWidget::itemSelectionChanged,
        this,
        &TaskRepairReferences::onIssueSelectionChanged
    );
    layout->addWidget(m_issueTree);

    m_detailLabel = new QLabel(container);
    m_detailLabel->setWordWrap(true);
    m_detailLabel->setMinimumWidth(0);
    layout->addWidget(m_detailLabel);

    m_pickReplaceCheck = new QCheckBox(tr("Pick replacement in 3D"), container);
    m_pickReplaceCheck->setToolTip(
        tr("Click any Face, Edge, or Vertex in the 3D view to re-bind the selected missing reference")
    );
    m_pickReplaceCheck->setChecked(true);
    layout->addWidget(m_pickReplaceCheck);

    auto* row1 = new QHBoxLayout;
    row1->setSpacing(4);
    m_suggestBtn = new QPushButton(tr("Closest Match"), container);
    m_suggestBtn->setToolTip(tr("Apply the closest geometric replacement suggestion"));
    m_suggestBtn->setMinimumWidth(0);
    connect(m_suggestBtn, &QPushButton::clicked, this, &TaskRepairReferences::onApplySuggestion);
    m_removeBtn = new QPushButton(tr("Remove"), container);
    m_removeBtn->setToolTip(tr("Remove the broken reference entry from the feature"));
    m_removeBtn->setMinimumWidth(0);
    connect(m_removeBtn, &QPushButton::clicked, this, &TaskRepairReferences::onRemoveMissing);
    row1->addWidget(m_suggestBtn);
    row1->addWidget(m_removeBtn);
    layout->addLayout(row1);

    auto* row2 = new QHBoxLayout;
    row2->setSpacing(4);
    m_editBtn = new QPushButton(tr("Edit Feature"), container);
    m_editBtn->setToolTip(tr("Open the selected feature for editing"));
    m_editBtn->setMinimumWidth(0);
    connect(m_editBtn, &QPushButton::clicked, this, &TaskRepairReferences::onEditFeature);
    m_refreshBtn = new QPushButton(tr("Re-scan"), container);
    m_refreshBtn->setToolTip(tr("Re-scan the document for broken references and errors"));
    m_refreshBtn->setMinimumWidth(0);
    connect(m_refreshBtn, &QPushButton::clicked, this, &TaskRepairReferences::refreshIssues);
    row2->addWidget(m_editBtn);
    row2->addWidget(m_refreshBtn);
    layout->addLayout(row2);

    groupLayout()->addWidget(container);
    refreshIssues();
}

TaskRepairReferences::~TaskRepairReferences()
{
    clearGhostOverlay();
}

void TaskRepairReferences::clearGhostOverlay()
{
    if (m_ghostRoot && m_ghostView) {
        if (auto* viewer = m_ghostView->getViewer()) {
            if (auto* root = dynamic_cast<SoSeparator*>(viewer->getSceneGraph())) {
                root->removeChild(m_ghostRoot);
            }
        }
    }
    m_ghostRoot = nullptr;
    m_ghostView = nullptr;
}

void TaskRepairReferences::showGhostForIssue(const ReferenceIssue& issue)
{
    clearGhostOverlay();
    if (!issue.isMissingSub || !issue.targetObj) {
        return;
    }

    Part::Feature* partFeat = resolveTargetPartFeature(issue.targetObj, issue.fullSub);
    if (!partFeat) {
        return;
    }

    const Part::TopoShape ghost = partFeat->getCachedElementShape(issue.missingElement.c_str());
    if (ghost.isNull()) {
        return;
    }

    Gui::Document* guiDoc = Gui::Application::Instance->getDocument(m_doc);
    if (!guiDoc) {
        return;
    }
    auto* view3d = dynamic_cast<Gui::View3DInventor*>(guiDoc->getActiveView());
    if (!view3d || !view3d->getViewer()) {
        return;
    }
    auto* sceneRoot = dynamic_cast<SoSeparator*>(view3d->getViewer()->getSceneGraph());
    if (!sceneRoot) {
        return;
    }

    const Base::Placement globalPlc = App::GeoFeature::getGlobalPlacement(partFeat);
    m_ghostRoot = buildGhostNode(ghost, globalPlc);
    if (m_ghostRoot) {
        sceneRoot->addChild(m_ghostRoot);
        m_ghostView = view3d;
    }
}

void TaskRepairReferences::refreshIssues()
{
    clearGhostOverlay();
    m_issueTree->clear();
    m_currentSuggestion = {};

    m_issues = ReferenceRepairUtils::collectIssues(m_doc);
    const QString okColor = QStringLiteral("#22c55e");
    const QString errColor = QStringLiteral("#f85149");
    const QColor errQColor(248, 81, 73);

    if (m_issues.empty()) {
        m_summaryLabel->setText(tr("All features and references are healthy."));
        m_summaryLabel->setStyleSheet(QStringLiteral("color: %1; font-weight: 600;").arg(okColor));
        m_detailLabel->clear();
        updateActionButtons();
        return;
    }

    m_summaryLabel->setText(
        tr("Found %1 broken reference(s) or error(s). Select an item to repair.")
            .arg(static_cast<int>(m_issues.size()))
    );
    m_summaryLabel->setStyleSheet(QStringLiteral("color: %1; font-weight: 600;").arg(errColor));

    for (std::size_t i = 0; i < m_issues.size(); ++i) {
        const auto& issue = m_issues[i];
        auto* item = new QTreeWidgetItem(m_issueTree);
        item->setData(0, Qt::UserRole, static_cast<int>(i));
        item->setText(0, QString::fromUtf8(issue.owner->Label.getValue()));
        if (issue.isMissingSub) {
            const QString targetLabel = issue.targetObj
                ? QString::fromUtf8(issue.targetObj->Label.getValue())
                : tr("Unknown");
            const QString refStr = QStringLiteral("%1.%2").arg(
                targetLabel,
                QString::fromUtf8(issue.missingElement.c_str())
            );
            item->setText(1, refStr);
            item->setToolTip(1, refStr);
            const QString issueStr = tr("Missing (%1)").arg(
                QString::fromUtf8(issue.propertyName.c_str())
            );
            item->setText(2, issueStr);
            item->setToolTip(2, issueStr);
        }
        else {
            item->setText(1, QStringLiteral("-"));
            const QString errStr = QString::fromUtf8(issue.statusMessage.c_str());
            item->setText(2, errStr);
            item->setToolTip(2, errStr);
        }
        item->setForeground(2, errQColor);
    }

    m_issueTree->setColumnWidth(0, 74);
    m_issueTree->setColumnWidth(1, 92);
    if (m_issueTree->topLevelItemCount() > 0) {
        m_issueTree->setCurrentItem(m_issueTree->topLevelItem(0));
    }
    updateActionButtons();
}

void TaskRepairReferences::onIssueSelectionChanged()
{
    m_currentSuggestion = {};
    clearGhostOverlay();

    auto* item = m_issueTree->currentItem();
    if (!item) {
        m_detailLabel->clear();
        updateActionButtons();
        return;
    }

    const int idx = item->data(0, Qt::UserRole).toInt();
    if (idx < 0 || static_cast<std::size_t>(idx) >= m_issues.size()) {
        updateActionButtons();
        return;
    }

    const auto& issue = m_issues[static_cast<std::size_t>(idx)];
    if (issue.isMissingSub) {
        showGhostForIssue(issue);
        m_currentSuggestion = ReferenceRepairUtils::suggestClosestElement(issue);

        QString detail = tr("<b>%1</b> → <code>%2</code> references missing <b>%3</b>.")
                             .arg(
                                 QString::fromUtf8(issue.owner->Label.getValue()),
                                 QString::fromUtf8(issue.propertyName.c_str()),
                                 QString::fromUtf8(issue.missingElement.c_str())
                             );
        if (m_ghostRoot) {
            detail += QStringLiteral(" ")
                + tr("Old geometry shown as red ghost in 3D.");
        }
        if (m_currentSuggestion.valid) {
            detail += QStringLiteral("<br>")
                + tr("Closest geometric match: <b>%1</b> (%2 mm).")
                      .arg(
                          QString::fromUtf8(m_currentSuggestion.elementName.c_str()),
                          QString::number(m_currentSuggestion.distanceMm, 'f', 2)
                      );
        }
        m_detailLabel->setText(detail);
    }
    else {
        m_detailLabel->setText(
            tr("<b>%1</b> reported error: %2")
                .arg(
                    QString::fromUtf8(issue.owner->Label.getValue()),
                    QString::fromUtf8(issue.statusMessage.c_str())
                )
        );
    }

    updateActionButtons();
}

void TaskRepairReferences::updateActionButtons()
{
    auto* item = m_issueTree->currentItem();
    bool hasIssue = false;
    bool isMissingSub = false;
    if (item) {
        const int idx = item->data(0, Qt::UserRole).toInt();
        if (idx >= 0 && static_cast<std::size_t>(idx) < m_issues.size()) {
            hasIssue = true;
            isMissingSub = m_issues[static_cast<std::size_t>(idx)].isMissingSub;
        }
    }

    m_pickReplaceCheck->setEnabled(isMissingSub);
    m_suggestBtn->setEnabled(isMissingSub && m_currentSuggestion.valid);
    m_removeBtn->setEnabled(isMissingSub);
    m_editBtn->setEnabled(hasIssue);
}

void TaskRepairReferences::onSelectionChanged(const Gui::SelectionChanges& msg)
{
    if (m_updatingSelection || msg.Type != Gui::SelectionChanges::AddSelection) {
        return;
    }
    if (!m_pickReplaceCheck->isChecked() || !m_doc) {
        return;
    }
    if (!msg.pDocName || std::strcmp(msg.pDocName, m_doc->getName()) != 0
        || !msg.pSubName || !msg.pSubName[0] || !msg.pObjectName || !msg.pObjectName[0]) {
        return;
    }

    auto* item = m_issueTree->currentItem();
    if (!item) {
        return;
    }
    const int idx = item->data(0, Qt::UserRole).toInt();
    if (idx < 0 || static_cast<std::size_t>(idx) >= m_issues.size()) {
        return;
    }
    const auto issue = m_issues[static_cast<std::size_t>(idx)];
    if (!issue.isMissingSub) {
        return;
    }

    App::DocumentObject* pickedObj = m_doc->getObject(msg.pObjectName);
    if (!pickedObj || pickedObj == issue.owner) {
        return;
    }

    const std::string fullSub(msg.pSubName);
    const char* pickedTail = Data::findElementName(msg.pSubName);
    const std::string pickedElt = (pickedTail && pickedTail[0]) ? pickedTail : fullSub;

    // When clicking a feature inside a PartDesign::Body (e.g. Body / "CenterBore.Edge4"),
    // resolve to the child feature unless the existing link itself stores a hierarchical sub-path
    // on the same container (e.g. Assembly Joint referencing MainAssembly / "Collar.Face2").
    const bool issueHasPath = issue.fullSub.find('.') != std::string::npos;
    if (!(issueHasPath && pickedObj == issue.targetObj)) {
        if (const auto dot = fullSub.rfind('.'); dot != std::string::npos) {
            const std::string objPath = fullSub.substr(0, dot + 1);
            if (App::DocumentObject* subObj = pickedObj->getSubObject(objPath.c_str())) {
                pickedObj = subObj;
            }
        }
    }
    if (!pickedObj || pickedObj == issue.owner) {
        return;
    }

    const TopAbs_ShapeEnum expected = expectedShapeTypeForName(issue.missingElement);
    const TopAbs_ShapeEnum got = expectedShapeTypeForName(pickedElt);
    if (expected != TopAbs_SHAPE && got != TopAbs_SHAPE && expected != got) {
        m_detailLabel->setText(
            tr("Type mismatch: expected %1, clicked %2.")
                .arg(
                    QString::fromUtf8(issue.missingElement.c_str()),
                    QString::fromUtf8(pickedElt.c_str())
                )
        );
        return;
    }

    m_updatingSelection = true;
    m_doc->openTransaction(QT_TRANSLATE_NOOP("Command", "Repair missing reference"));
    const bool ok = ReferenceRepairUtils::replaceMissingReference(issue, pickedObj, pickedElt);
    if (ok) {
        m_doc->recompute();
        m_doc->commitTransaction();
    }
    else {
        m_doc->abortTransaction();
    }
    Gui::Selection().clearSelection();
    m_updatingSelection = false;

    refreshIssues();
}

void TaskRepairReferences::onApplySuggestion()
{
    auto* item = m_issueTree->currentItem();
    if (!item || !m_currentSuggestion.valid || !m_doc) {
        return;
    }
    const int idx = item->data(0, Qt::UserRole).toInt();
    if (idx < 0 || static_cast<std::size_t>(idx) >= m_issues.size()) {
        return;
    }
    const auto issue = m_issues[static_cast<std::size_t>(idx)];

    m_doc->openTransaction(QT_TRANSLATE_NOOP("Command", "Apply suggested reference repair"));
    const bool ok = ReferenceRepairUtils::replaceMissingReference(
        issue,
        issue.targetObj,
        m_currentSuggestion.elementName
    );
    if (ok) {
        m_doc->recompute();
        m_doc->commitTransaction();
    }
    else {
        m_doc->abortTransaction();
    }
    refreshIssues();
}

void TaskRepairReferences::onRemoveMissing()
{
    auto* item = m_issueTree->currentItem();
    if (!item || !m_doc) {
        return;
    }
    const int idx = item->data(0, Qt::UserRole).toInt();
    if (idx < 0 || static_cast<std::size_t>(idx) >= m_issues.size()) {
        return;
    }
    const auto issue = m_issues[static_cast<std::size_t>(idx)];

    m_doc->openTransaction(QT_TRANSLATE_NOOP("Command", "Remove missing reference"));
    const bool ok = ReferenceRepairUtils::removeMissingReference(issue);
    if (ok) {
        m_doc->recompute();
        m_doc->commitTransaction();
    }
    else {
        m_doc->abortTransaction();
    }
    refreshIssues();
}

void TaskRepairReferences::onEditFeature()
{
    auto* item = m_issueTree->currentItem();
    if (!item || !m_doc) {
        return;
    }
    const int idx = item->data(0, Qt::UserRole).toInt();
    if (idx < 0 || static_cast<std::size_t>(idx) >= m_issues.size()) {
        return;
    }
    App::DocumentObject* owner = m_issues[static_cast<std::size_t>(idx)].owner;
    if (!owner) {
        return;
    }
    clearGhostOverlay();
    Gui::Control().closeDialog();
    if (Gui::Document* guiDoc = Gui::Application::Instance->getDocument(m_doc)) {
        if (auto* vp = guiDoc->getViewProvider(owner)) {
            guiDoc->setEdit(vp, 0);
        }
    }
}

TaskDlgRepairReferences::TaskDlgRepairReferences(App::Document* doc)
{
    m_widget = new TaskRepairReferences(doc);
    Content.push_back(m_widget);
}

TaskDlgRepairReferences::~TaskDlgRepairReferences() = default;

bool TaskDlgRepairReferences::reject()
{
    if (m_widget) {
        m_widget->clearGhostOverlay();
    }
    return true;
}

}  // namespace PartGui

#include "moc_TaskRepairReferences.cpp"
