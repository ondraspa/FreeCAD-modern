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
#include <unordered_set>
#include <vector>

#include <QApplication>

#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Face.hxx>
#include <TopoDS_Shape.hxx>

#include <App/Document.h>
#include <Base/Exception.h>
#include <Base/Tools.h>
#include <Gui/Application.h>
#include <Gui/Command.h>
#include <Gui/Document.h>
#include <Gui/Notifications.h>
#include <Gui/Selection/SelectionFilter.h>
#include <Gui/View3DInventor.h>
#include <Gui/View3DInventorViewer.h>
#include <Mod/Part/App/PartFeature.h>
#include <Mod/Sketcher/App/SketchObject.h>

#include "DrawSketchHandler.h"
#include "DrawSketchHandlerExternal.h"
#include "Utils.h"
#include "ViewProviderSketch.h"

namespace SketcherGui
{

/**
 * 1-click Convert Entities helper & interactive Sketcher handler.
 *
 * Projects selected 3D edges or whole 3D face boundary loops directly as associative
 * defining sketch geometry (SketchObject::addExternal(..., defining=true)) so the user
 * can immediately pad/pocket/trim against existing 3D model silhouettes without manually
 * tracing over purple reference edges.
 */
class DrawSketchHandlerConvertEntities: public DrawSketchHandler
{
    Q_DECLARE_TR_FUNCTIONS(SketcherGui::DrawSketchHandlerConvertEntities)

public:
    DrawSketchHandlerConvertEntities() = default;
    ~DrawSketchHandlerConvertEntities() override
    {
        Gui::Selection().rmvSelectionGate();
    }

    /// Converts a single 3D Edge or whole 3D Face boundary loop into defining sketch geometry.
    /// Returns the number of defining curves added.
    static int convertReferenceToDefining(
        Sketcher::SketchObject* sketch,
        App::DocumentObject* targetObj,
        const std::string& subName,
        bool construction = false
    )
    {
        if (!sketch || !targetObj || subName.empty()) {
            return 0;
        }

        App::DocumentObject* resolvedObj = targetObj;
        std::string resolvedSub = subName;
        if (auto* subTarget = targetObj->getSubObject(subName.c_str())) {
            if (subTarget != targetObj) {
                resolvedObj = subTarget;
                const auto dot = subName.rfind('.');
                if (dot != std::string::npos) {
                    resolvedSub = subName.substr(dot + 1);
                }
            }
        }

        Sketcher::SketchObject::eReasonList reason;
        if (!sketch->isExternalAllowed(resolvedObj->getDocument(), resolvedObj, &reason)) {
            return 0;
        }

        const bool defining = !construction;
        const auto dot = resolvedSub.rfind('.');
        const std::string prefix
            = (dot != std::string::npos) ? resolvedSub.substr(0, dot + 1) : "";
        const std::string leaf
            = (dot != std::string::npos) ? resolvedSub.substr(dot + 1) : resolvedSub;

        if (leaf.starts_with("Edge")) {
            return (sketch->addExternal(resolvedObj, resolvedSub.c_str(), defining, false) >= 0)
                ? 1
                : 0;
        }

        if (leaf.starts_with("Face")) {
            // Expand whole face boundary loop into individual defining edge projections
            const auto* feat = dynamic_cast<const Part::Feature*>(resolvedObj);
            if (!feat) {
                return (sketch->addExternal(resolvedObj, resolvedSub.c_str(), defining, false) >= 0)
                    ? 1
                    : 0;
            }
            const TopoDS_Shape shape = feat->Shape.getValue();
            if (shape.IsNull()) {
                return 0;
            }

            int faceIdx = 0;
            try {
                faceIdx = std::stoi(leaf.substr(4));
            }
            catch (...) {
                return 0;
            }

            TopTools_IndexedMapOfShape faceMap;
            TopExp::MapShapes(shape, TopAbs_FACE, faceMap);
            if (faceIdx < 1 || faceIdx > faceMap.Extent()) {
                return 0;
            }

            TopTools_IndexedMapOfShape edgeMap;
            TopExp::MapShapes(shape, TopAbs_EDGE, edgeMap);

            const TopoDS_Face& face = TopoDS::Face(faceMap.FindKey(faceIdx));
            std::unordered_set<int> seenEdges;
            int added = 0;
            for (TopExp_Explorer exp(face, TopAbs_EDGE); exp.More(); exp.Next()) {
                const int eIdx = edgeMap.FindIndex(exp.Current());
                if (eIdx <= 0 || !seenEdges.insert(eIdx).second) {
                    continue;
                }
                const std::string edgeSub = prefix + "Edge" + std::to_string(eIdx);
                try {
                    if (sketch->addExternal(resolvedObj, edgeSub.c_str(), defining, false) >= 0) {
                        ++added;
                    }
                }
                catch (const Base::Exception&) {
                    // Ignore duplicate or degenerate edge projection on the same loop
                }
            }
            return added;
        }

        return 0;
    }

    void mouseMove(SnapManager::SnapHandle snapHandle) override
    {
        Q_UNUSED(snapHandle);
        if (Gui::Selection().getPreselection().pObjectName) {
            applyCursor();
        }
    }

    bool pressButton(Base::Vector2d onSketchPos) override
    {
        Q_UNUSED(onSketchPos);
        return true;
    }

    bool releaseButton(Base::Vector2d onSketchPos) override
    {
        Q_UNUSED(onSketchPos);
        return true;
    }

    bool onSelectionChanged(const Gui::SelectionChanges& msg) override
    {
        if (msg.Type != Gui::SelectionChanges::AddSelection) {
            return false;
        }
        auto* sketch = sketchgui ? sketchgui->getSketchObject() : nullptr;
        if (!sketch || !sketch->getDocument()) {
            return false;
        }
        App::DocumentObject* obj = sketch->getDocument()->getObject(msg.pObjectName);
        if (!obj || Base::Tools::isNullOrEmpty(msg.pSubName)) {
            return false;
        }
        const std::string subName(msg.pSubName);
        if (subName.find("Edge") == std::string::npos && subName.find("Face") == std::string::npos) {
            return false;
        }

        try {
            openCommand(QT_TRANSLATE_NOOP("Command", "Convert entities"));
            const int added = convertReferenceToDefining(
                sketch,
                obj,
                subName,
                sketchgui->getGeometryCreationMode() == GeometryCreationMode::Construction
            );
            if (added > 0) {
                commitCommand();
                tryAutoRecomputeIfNotSolve(sketch);
            }
            else {
                abortCommand();
            }
        }
        catch (const Base::Exception&) {
            Gui::NotifyError(
                sketchgui,
                QT_TRANSLATE_NOOP("Notifications", "Error"),
                QT_TRANSLATE_NOOP("Notifications", "Failed to convert entity into sketch")
            );
            abortCommand();
        }
        Gui::Selection().clearSelection();
        return true;
    }

private:
    void activated() override
    {
        setAxisPickStyle(false);
        if (auto* gdoc = Gui::Application::Instance ? Gui::Application::Instance->activeDocument() : nullptr) {
            if (auto* mdi = gdoc->getActiveView(); mdi && mdi->isDerivedFrom<Gui::View3DInventor>()) {
                static_cast<Gui::View3DInventor*>(mdi)->getViewer()->setSelectionEnabled(true);
            }
        }
        Gui::Selection().clearSelection();
        Gui::Selection().rmvSelectionGate();
        Gui::Selection().addSelectionGate(new ExternalSelection(sketchgui->getObject()));
    }

    void deactivated() override
    {
        Gui::Selection().rmvSelectionGate();
        setAxisPickStyle(true);
    }

    QString getCrosshairCursorSVGName() const override
    {
        return QStringLiteral("Sketcher_Pointer_External");
    }
};

}  // namespace SketcherGui
