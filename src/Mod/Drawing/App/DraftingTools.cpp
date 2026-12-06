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
#include <cctype>
#include <cmath>
#include <cstdlib>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <map>
#include <numbers>
#include <set>
#include <sstream>

#include <BRep_Builder.hxx>
#include <BRepBuilderAPI_MakeEdge.hxx>
#include <BRepBuilderAPI_MakePolygon.hxx>
#include <TopoDS_Compound.hxx>
#include <gp_Ax2.hxx>
#include <gp_Dir.hxx>
#include <gp_Pnt.hxx>

#include <App/Document.h>
#include <App/DocumentObject.h>
#include <App/GeoFeatureGroupExtension.h>
#include <App/Link.h>
#include <App/Part.h>
#include <App/PropertyGeo.h>
#include <App/PropertyLinks.h>
#include <App/PropertyStandard.h>
#include <App/PropertyUnits.h>
#include <Base/BoundBox.h>
#include <Base/Type.h>
#include <Mod/Drawing/App/ProjectionMath.h>
#include <Mod/Part/App/Part2DObject.h>
#include <Mod/Part/App/PartFeature.h>
#include <Mod/Spreadsheet/App/Cell.h>
#include <Mod/Spreadsheet/App/Sheet.h>
#include <Mod/TechDraw/App/DrawBrokenView.h>
#include <Mod/TechDraw/App/DrawComplexSection.h>
#include <Mod/TechDraw/App/DrawPage.h>
#include <Mod/TechDraw/App/DrawTemplate.h>
#include <Mod/TechDraw/App/DrawViewBalloon.h>
#include <Mod/TechDraw/App/DrawViewClip.h>
#include <Mod/TechDraw/App/DrawViewPart.h>
#include <Mod/TechDraw/App/DrawViewSpreadsheet.h>
#include <Mod/TechDraw/App/DrawViewSymbol.h>
#include <Mod/TechDraw/App/Geometry.h>

#include "DraftingTools.h"

namespace Drawing
{

namespace
{

std::string xmlEscape(const std::string& raw)
{
    std::string out;
    out.reserve(raw.size());
    for (char c : raw) {
        switch (c) {
            case '&':
                out += "&amp;";
                break;
            case '<':
                out += "&lt;";
                break;
            case '>':
                out += "&gt;";
                break;
            case '"':
                out += "&quot;";
                break;
            case '\'':
                out += "&apos;";
                break;
            default:
                out.push_back(c);
                break;
        }
    }
    return out;
}

std::string formatCleanNumber(double value, int maxDecimals = 2)
{
    std::ostringstream oss;
    oss << std::fixed << std::setprecision(maxDecimals) << value;
    std::string s = oss.str();
    if (s.find('.') != std::string::npos) {
        while (!s.empty() && s.back() == '0') {
            s.pop_back();
        }
        if (!s.empty() && s.back() == '.') {
            s.push_back('0');
        }
    }
    return s;
}

template<typename PropT>
PropT* ensureDynamicProp(
    App::DocumentObject* obj,
    const char* typeName,
    const char* propName,
    const char* groupName,
    const char* doc
)
{
    if (!obj) {
        return nullptr;
    }
    if (auto* existing = dynamic_cast<PropT*>(obj->getPropertyByName(propName))) {
        return existing;
    }
    return dynamic_cast<PropT*>(obj->addDynamicProperty(typeName, propName, groupName, doc));
}

bool getBoolProp(const App::DocumentObject* obj, const char* name, bool defVal = false)
{
    if (!obj) {
        return defVal;
    }
    if (auto* p = dynamic_cast<const App::PropertyBool*>(obj->getPropertyByName(name))) {
        return p->getValue();
    }
    return defVal;
}

double getFloatProp(const App::DocumentObject* obj, const char* name, double defVal = 0.0)
{
    if (!obj) {
        return defVal;
    }
    if (auto* p = dynamic_cast<const App::PropertyFloat*>(obj->getPropertyByName(name))) {
        return p->getValue();
    }
    return defVal;
}

std::string getEnumOrStringProp(const App::DocumentObject* obj, const char* name)
{
    if (!obj) {
        return {};
    }
    const App::Property* prop = obj->getPropertyByName(name);
    if (!prop) {
        return {};
    }
    if (auto* e = dynamic_cast<const App::PropertyEnumeration*>(prop)) {
        return e->isValid() ? std::string(e->getValueAsString()) : std::string();
    }
    if (auto* s = dynamic_cast<const App::PropertyString*>(prop)) {
        return s->getStrValue();
    }
    return {};
}

int countHoleInstancesInProfile(const App::DocumentObject* holeObj)
{
    if (!holeObj) {
        return 1;
    }
    const auto* profProp = dynamic_cast<const App::PropertyLinkSub*>(holeObj->getPropertyByName("Profile"));
    if (!profProp || !profProp->getValue()) {
        return 1;
    }
    auto* partFeat = dynamic_cast<Part::Feature*>(profProp->getValue());
    if (!partFeat) {
        return 1;
    }
    const TopoDS_Shape shape = partFeat->Shape.getValue();
    if (shape.IsNull()) {
        return 1;
    }
    // Count distinct circular edges or vertices in the profile sketch
    int edgeCount = 0;
    for (const auto& sub : profProp->getSubValues()) {
        if (sub.rfind("Edge", 0) == 0 || sub.rfind("Vertex", 0) == 0) {
            ++edgeCount;
        }
    }
    if (edgeCount > 1) {
        return edgeCount;
    }
    return 1;
}

std::string extractObjectMaterial(const App::DocumentObject* obj)
{
    if (!obj) {
        return {};
    }
    if (auto* s = dynamic_cast<const App::PropertyString*>(obj->getPropertyByName("MaterialName"))) {
        if (!s->getStrValue().empty()) {
            return s->getStrValue();
        }
    }
    if (auto* m = dynamic_cast<const App::PropertyMap*>(obj->getPropertyByName("Material"))) {
        const auto& vals = m->getValues();
        if (auto it = vals.find("Name"); it != vals.end() && !it->second.empty()) {
            return it->second;
        }
    }
    return {};
}

std::string extractObjectDescription(const App::DocumentObject* obj)
{
    if (!obj) {
        return {};
    }
    for (const char* propName : {"Description", "Label2"}) {
        if (auto* s = dynamic_cast<const App::PropertyString*>(obj->getPropertyByName(propName))) {
            if (!s->getStrValue().empty()) {
                return s->getStrValue();
            }
        }
    }
    return obj->Label.getStrValue();
}

App::DocumentObject* unwrapLinkTarget(App::DocumentObject* obj)
{
    if (!obj) {
        return nullptr;
    }
    if (auto* link = dynamic_cast<App::Link*>(obj)) {
        if (App::DocumentObject* target = link->getLinkedObject(true)) {
            return target;
        }
    }
    return obj;
}

}  // namespace

//===========================================================================
// DrawViewDatum & DrawViewGDT
//===========================================================================

PROPERTY_SOURCE(Drawing::DrawViewDatum, TechDraw::DrawViewSymbol)

DrawViewDatum::DrawViewDatum()
{
    static const char* group = "Datum Symbol";
    ADD_PROPERTY_TYPE(DatumLetter, ("A"), group, App::Prop_None, "Datum identification letter (e.g. A, B, C)");
    ADD_PROPERTY_TYPE(FilledTriangle, (true), group, App::Prop_None, "Use filled datum triangle per ISO 5459 / ASME Y14.5");
    ADD_PROPERTY_TYPE(StemLength, (8.0), group, App::Prop_None, "Stem length in mm between triangle base and datum frame");
    refreshSymbolSvg();
}

short DrawViewDatum::mustExecute() const
{
    if (!isRestoring()) {
        if (DatumLetter.isTouched() || FilledTriangle.isTouched() || StemLength.isTouched()) {
            return 1;
        }
    }
    return TechDraw::DrawViewSymbol::mustExecute();
}

void DrawViewDatum::refreshSymbolSvg()
{
    DatumSymbolSpec spec;
    spec.letter = DatumLetter.getStrValue().empty() ? "A" : DatumLetter.getStrValue();
    spec.filledTriangle = FilledTriangle.getValue();
    spec.stemLengthMm = std::max(2.0, StemLength.getValue());
    Symbol.setValue(DraftingTools::buildDatumFeatureSvg(spec));
}

App::DocumentObjectExecReturn* DrawViewDatum::execute()
{
    refreshSymbolSvg();
    return TechDraw::DrawViewSymbol::execute();
}

PROPERTY_SOURCE(Drawing::DrawViewGDT, TechDraw::DrawViewSymbol)

DrawViewGDT::DrawViewGDT()
{
    static const char* group = "GD&T Frame";
    ADD_PROPERTY_TYPE(Characteristic, ("Position"), group, App::Prop_None, "Geometric characteristic type");
    ADD_PROPERTY_TYPE(DiameterZone, (true), group, App::Prop_None, "Prefix tolerance value with cylindrical diameter symbol Ø");
    ADD_PROPERTY_TYPE(ToleranceValue, ("0.05"), group, App::Prop_None, "Geometric tolerance zone width");
    ADD_PROPERTY_TYPE(MaterialModifier, ("None"), group, App::Prop_None, "Material condition modifier (None, MMC, LMC, RFS)");
    ADD_PROPERTY_TYPE(DatumPrimary, ("A"), group, App::Prop_None, "Primary datum reference");
    ADD_PROPERTY_TYPE(DatumSecondary, (""), group, App::Prop_None, "Secondary datum reference");
    ADD_PROPERTY_TYPE(DatumTertiary, (""), group, App::Prop_None, "Tertiary datum reference");
    refreshSymbolSvg();
}

short DrawViewGDT::mustExecute() const
{
    if (!isRestoring()) {
        if (Characteristic.isTouched() || DiameterZone.isTouched() || ToleranceValue.isTouched()
            || MaterialModifier.isTouched() || DatumPrimary.isTouched()
            || DatumSecondary.isTouched() || DatumTertiary.isTouched()) {
            return 1;
        }
    }
    return TechDraw::DrawViewSymbol::mustExecute();
}

void DrawViewGDT::refreshSymbolSvg()
{
    FeatureControlFrameSpec spec;
    spec.characteristic = DraftingTools::characteristicFromString(Characteristic.getStrValue());
    spec.diameterZone = DiameterZone.getValue();
    spec.toleranceValue = ToleranceValue.getStrValue();
    spec.materialModifier = DraftingTools::materialModifierFromString(MaterialModifier.getStrValue());
    spec.datumA = DatumPrimary.getStrValue();
    spec.datumB = DatumSecondary.getStrValue();
    spec.datumC = DatumTertiary.getStrValue();
    Symbol.setValue(DraftingTools::buildFeatureControlFrameSvg(spec));
}

App::DocumentObjectExecReturn* DrawViewGDT::execute()
{
    refreshSymbolSvg();
    return TechDraw::DrawViewSymbol::execute();
}

//===========================================================================
// 2D Break View Helpers
//===========================================================================

std::pair<Base::Vector3d, Base::Vector3d> DraftingTools::compute3DBreakPointsFrom2DViewCut(
    const TechDraw::DrawViewPart* baseView,
    double cut1ViewMm,
    double cut2ViewMm,
    bool verticalBreakLine
)
{
    if (!baseView) {
        return {Base::Vector3d(cut1ViewMm, 0.0, 0.0), Base::Vector3d(cut2ViewMm, 0.0, 0.0)};
    }

    const Base::Vector3d centroid = baseView->getOriginalCentroid();
    const gp_Ax2 cs = baseView->getProjectionCS(centroid);
    const gp_Dir xDir = cs.XDirection();
    const gp_Dir yDir = cs.YDirection();

    const Base::Vector3d bx(xDir.X(), xDir.Y(), xDir.Z());
    const Base::Vector3d by(yDir.X(), yDir.Y(), yDir.Z());

    const double cMin = std::min(cut1ViewMm, cut2ViewMm);
    const double cMax = std::max(cut1ViewMm, cut2ViewMm);

    if (verticalBreakLine) {
        // Vertical break lines cut along the view's horizontal X axis
        return {centroid + bx * cMin, centroid + bx * cMax};
    }
    // Horizontal break lines cut along the view's vertical Y axis
    return {centroid + by * cMin, centroid + by * cMax};
}

TechDraw::DrawBrokenView* DraftingTools::createBrokenViewFrom2DCut(
    TechDraw::DrawPage* page,
    TechDraw::DrawViewPart* baseView,
    double cut1ViewMm,
    double cut2ViewMm,
    bool verticalBreakLine,
    double gapMm
)
{
    if (!page || !baseView || !page->getDocument()) {
        return nullptr;
    }
    if (std::abs(cut2ViewMm - cut1ViewMm) < 1e-3) {
        return nullptr;
    }

    App::Document* doc = page->getDocument();
    const auto pts3d = compute3DBreakPointsFrom2DViewCut(
        baseView,
        cut1ViewMm,
        cut2ViewMm,
        verticalBreakLine
    );

    // Create a hidden 3D Part::Feature edge defining the exact break span in 3D space
    // so TechDraw::DrawBrokenView executes natively and stays 100% compatible with upstream FreeCAD.
    auto* breakLineObj = doc->addObject<Part::Feature>("BreakSpan");
    if (!breakLineObj) {
        return nullptr;
    }
    const gp_Pnt p1(pts3d.first.x, pts3d.first.y, pts3d.first.z);
    const gp_Pnt p2(pts3d.second.x, pts3d.second.y, pts3d.second.z);
    breakLineObj->Shape.setValue(BRepBuilderAPI_MakeEdge(p1, p2).Edge());
    breakLineObj->Visibility.setValue(false);
    breakLineObj->recomputeFeature();

    // If baseView is already a DrawBrokenView, append the new break to it in place!
    if (auto* existingBroken = dynamic_cast<TechDraw::DrawBrokenView*>(baseView)) {
        auto breaks = existingBroken->Breaks.getValues();
        breaks.push_back(breakLineObj);
        existingBroken->Breaks.setValues(breaks);
        existingBroken->Gap.setValue(std::max(1.0, gapMm));
        existingBroken->recomputeFeature();
        return existingBroken;
    }

    auto* brokenView = doc->addObject<TechDraw::DrawBrokenView>("BrokenView");
    if (!brokenView) {
        return nullptr;
    }

    brokenView->Label.setValue(baseView->Label.getStrValue() + " (Broken)");
    brokenView->Source.setValues(baseView->Source.getValues());
    brokenView->XSource.setValues(baseView->XSource.getValues());
    brokenView->Direction.setValue(baseView->Direction.getValue());
    brokenView->XDirection.setValue(baseView->XDirection.getValue());
    brokenView->ScaleType.setValue(baseView->ScaleType.getValue());
    brokenView->Scale.setValue(baseView->Scale.getValue());
    brokenView->Rotation.setValue(baseView->Rotation.getValue());
    brokenView->X.setValue(baseView->X.getValue());
    brokenView->Y.setValue(baseView->Y.getValue());
    brokenView->Gap.setValue(std::max(1.0, gapMm));
    brokenView->Breaks.setValues({breakLineObj});

    // Record 2D break metadata as dynamic properties for inspection/editing
    if (auto* dirProp = ensureDynamicProp<App::PropertyString>(
            brokenView,
            "App::PropertyString",
            "BreakOrientation2D",
            "Broken view",
            "2D break line orientation (Vertical or Horizontal)"
        )) {
        dirProp->setValue(verticalBreakLine ? "Vertical" : "Horizontal");
    }
    if (auto* c1Prop = ensureDynamicProp<App::PropertyFloat>(
            brokenView,
            "App::PropertyFloat",
            "BreakCut1Mm",
            "Broken view",
            "First 2D break coordinate in unscaled view mm"
        )) {
        c1Prop->setValue(std::min(cut1ViewMm, cut2ViewMm));
    }
    if (auto* c2Prop = ensureDynamicProp<App::PropertyFloat>(
            brokenView,
            "App::PropertyFloat",
            "BreakCut2Mm",
            "Broken view",
            "Second 2D break coordinate in unscaled view mm"
        )) {
        c2Prop->setValue(std::max(cut1ViewMm, cut2ViewMm));
    }

    // Preserve any parent alignment on the replacement broken view
    if (TechDraw::DrawView* parentAligned = ProjectionMath::getParentAlignedView(baseView)) {
        const AlignmentKind mode = ProjectionMath::getViewAlignmentMode(baseView);
        Base::Vector3d alignVec(0.0, 0.0, 0.0);
        if (auto* vp = dynamic_cast<App::PropertyVector*>(baseView->getPropertyByName("AlignmentVector"))) {
            alignVec = vp->getValue();
        }
        ProjectionMath::attachViewAlignment(brokenView, parentAligned, mode, alignVec);
    }

    page->addView(brokenView, false);
    page->removeView(baseView);
    brokenView->recomputeFeature();
    return brokenView;
}

//===========================================================================
// In-Place Crop View Helpers
//===========================================================================

TechDraw::DrawViewClip* DraftingTools::cropViewInPlace(
    TechDraw::DrawPage* page,
    TechDraw::DrawViewPart* targetView,
    double centerPageX,
    double centerPageY,
    double widthMm,
    double heightMm,
    bool showFrame
)
{
    if (!page || !targetView || !page->getDocument()) {
        return nullptr;
    }

    App::Document* doc = page->getDocument();
    auto* clip = doc->addObject<TechDraw::DrawViewClip>("CropClip");
    if (!clip) {
        return nullptr;
    }

    const double cleanW = std::max(5.0, widthMm);
    const double cleanH = std::max(5.0, heightMm);
    const double offsetX = targetView->X.getValue() - centerPageX;
    const double offsetY = targetView->Y.getValue() - centerPageY;

    clip->Label.setValue(targetView->Label.getStrValue() + " (Crop)");
    clip->X.setValue(centerPageX);
    clip->Y.setValue(centerPageY);
    clip->ShowFrame.setValue(showFrame);

    page->addView(clip, false);
    clip->Width.setValue(cleanW);
    clip->Height.setValue(cleanH);
    clip->addView(targetView);

    // DrawViewClip positions child views relative to the clip center
    targetView->X.setValue(offsetX);
    targetView->Y.setValue(offsetY);

    clip->recomputeFeature();
    return clip;
}

//===========================================================================
// GD&T & Datum Symbol Builders
//===========================================================================

std::string DraftingTools::characteristicSymbolString(GdtCharacteristic ch)
{
    switch (ch) {
        case GdtCharacteristic::Straightness:
            return "⏤";
        case GdtCharacteristic::Flatness:
            return "⏥";
        case GdtCharacteristic::Circularity:
            return "○";
        case GdtCharacteristic::Cylindricity:
            return "⌭";
        case GdtCharacteristic::ProfileOfLine:
            return "⌒";
        case GdtCharacteristic::ProfileOfSurface:
            return "⌓";
        case GdtCharacteristic::Parallelism:
            return "∥";
        case GdtCharacteristic::Perpendicularity:
            return "⟂";
        case GdtCharacteristic::Angularity:
            return "∠";
        case GdtCharacteristic::Position:
            return "⌖";
        case GdtCharacteristic::Concentricity:
            return "◎";
        case GdtCharacteristic::Symmetry:
            return "⌯";
        case GdtCharacteristic::CircularRunout:
            return "↗";
        case GdtCharacteristic::TotalRunout:
            return "⇗";
    }
    return "⌖";
}

GdtCharacteristic DraftingTools::characteristicFromString(const std::string& name)
{
    std::string lower;
    lower.reserve(name.size());
    for (unsigned char c : name) {
        if (std::isalnum(c)) {
            lower.push_back(static_cast<char>(std::tolower(c)));
        }
    }
    if (lower == "straightness") {
        return GdtCharacteristic::Straightness;
    }
    if (lower == "flatness") {
        return GdtCharacteristic::Flatness;
    }
    if (lower == "circularity" || lower == "roundness") {
        return GdtCharacteristic::Circularity;
    }
    if (lower == "cylindricity") {
        return GdtCharacteristic::Cylindricity;
    }
    if (lower == "profileofline" || lower == "lineprofile") {
        return GdtCharacteristic::ProfileOfLine;
    }
    if (lower == "profileofsurface" || lower == "surfaceprofile") {
        return GdtCharacteristic::ProfileOfSurface;
    }
    if (lower == "parallelism") {
        return GdtCharacteristic::Parallelism;
    }
    if (lower == "perpendicularity") {
        return GdtCharacteristic::Perpendicularity;
    }
    if (lower == "angularity") {
        return GdtCharacteristic::Angularity;
    }
    if (lower == "concentricity" || lower == "coaxiality") {
        return GdtCharacteristic::Concentricity;
    }
    if (lower == "symmetry") {
        return GdtCharacteristic::Symmetry;
    }
    if (lower == "circularrunout" || lower == "runout") {
        return GdtCharacteristic::CircularRunout;
    }
    if (lower == "totalrunout") {
        return GdtCharacteristic::TotalRunout;
    }
    return GdtCharacteristic::Position;
}

std::string DraftingTools::materialModifierSymbolString(MaterialConditionModifier mod)
{
    switch (mod) {
        case MaterialConditionModifier::MMC:
            return "Ⓜ";
        case MaterialConditionModifier::LMC:
            return "Ⓛ";
        case MaterialConditionModifier::RFS:
            return "Ⓢ";
        case MaterialConditionModifier::None:
            return {};
    }
    return {};
}

MaterialConditionModifier DraftingTools::materialModifierFromString(const std::string& name)
{
    if (name == "MMC" || name == "M" || name == "Ⓜ") {
        return MaterialConditionModifier::MMC;
    }
    if (name == "LMC" || name == "L" || name == "Ⓛ") {
        return MaterialConditionModifier::LMC;
    }
    if (name == "RFS" || name == "S" || name == "Ⓢ") {
        return MaterialConditionModifier::RFS;
    }
    return MaterialConditionModifier::None;
}

std::string DraftingTools::buildDatumFeatureSvg(const DatumSymbolSpec& spec)
{
    const std::string letter = xmlEscape(spec.letter.empty() ? "A" : spec.letter);
    const double boxSize = 7.0;
    const double stem = std::max(3.0, spec.stemLengthMm);
    const double triBase = 4.0;
    const double triHeight = 3.5;
    const double totalW = boxSize + 4.0;
    const double totalH = boxSize + stem + triHeight + 2.0;
    const double cx = totalW * 0.5;
    const double boxTop = 1.0;
    const double boxBottom = boxTop + boxSize;
    const double triApexY = boxBottom + stem;
    const double triBaseY = triApexY + triHeight;

    std::ostringstream svg;
    svg << "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
        << "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"" << totalW << "mm\" height=\""
        << totalH << "mm\" viewBox=\"0 0 " << totalW << " " << totalH << "\">\n"
        << "  <g stroke=\"#000000\" stroke-width=\"0.35\" fill=\"none\">\n"
        << "    <rect x=\"" << (cx - boxSize * 0.5) << "\" y=\"" << boxTop << "\" width=\""
        << boxSize << "\" height=\"" << boxSize << "\" fill=\"#ffffff\"/>\n"
        << "    <line x1=\"" << cx << "\" y1=\"" << boxBottom << "\" x2=\"" << cx << "\" y2=\""
        << triApexY << "\"/>\n"
        << "    <polygon points=\"" << cx << "," << triApexY << " " << (cx - triBase * 0.5) << ","
        << triBaseY << " " << (cx + triBase * 0.5) << "," << triBaseY << "\" fill=\""
        << (spec.filledTriangle ? "#000000" : "#ffffff") << "\"/>\n"
        << "    <line x1=\"" << (cx - triBase * 0.8) << "\" y1=\"" << triBaseY << "\" x2=\""
        << (cx + triBase * 0.8) << "\" y2=\"" << triBaseY << "\"/>\n"
        << "  </g>\n"
        << "  <text x=\"" << cx << "\" y=\"" << (boxTop + boxSize * 0.72)
        << "\" font-family=\"osifont, sans-serif\" font-size=\"4.2\" font-weight=\"bold\" "
           "text-anchor=\"middle\" fill=\"#000000\">"
        << letter << "</text>\n"
        << "</svg>\n";
    return svg.str();
}

std::string DraftingTools::buildFeatureControlFrameSvg(const FeatureControlFrameSpec& spec)
{
    const double rowH = 7.0;
    const double symCellW = 7.0;

    std::string tolText;
    if (spec.diameterZone) {
        tolText += "Ø";
    }
    tolText += (spec.toleranceValue.empty() ? "0.05" : spec.toleranceValue);
    const std::string matSym = materialModifierSymbolString(spec.materialModifier);
    if (!matSym.empty()) {
        tolText += " " + matSym;
    }

    const double tolCellW = std::max(14.0, static_cast<double>(tolText.size()) * 2.2 + 4.0);

    struct DatumCell
    {
        std::string text;
        double width;
    };
    std::vector<DatumCell> datums;
    auto pushDatum = [&datums](const std::string& d, MaterialConditionModifier mod) {
        if (d.empty()) {
            return;
        }
        std::string txt = d;
        const std::string modStr = materialModifierSymbolString(mod);
        if (!modStr.empty()) {
            txt += " " + modStr;
        }
        const double w = std::max(7.0, static_cast<double>(txt.size()) * 2.4 + 3.0);
        datums.push_back({txt, w});
    };
    pushDatum(spec.datumA, spec.datumAModifier);
    pushDatum(spec.datumB, spec.datumBModifier);
    pushDatum(spec.datumC, spec.datumCModifier);

    double totalW = symCellW + tolCellW;
    for (const auto& dc : datums) {
        totalW += dc.width;
    }

    const double pad = 1.0;
    const double svgW = totalW + 2.0 * pad;
    const double svgH = rowH + 2.0 * pad;

    std::ostringstream svg;
    svg << "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
        << "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"" << svgW << "mm\" height=\"" << svgH
        << "mm\" viewBox=\"0 0 " << svgW << " " << svgH << "\">\n"
        << "  <g stroke=\"#000000\" stroke-width=\"0.35\" fill=\"none\">\n"
        << "    <rect x=\"" << pad << "\" y=\"" << pad << "\" width=\"" << totalW << "\" height=\""
        << rowH << "\" fill=\"#ffffff\"/>\n";

    double curX = pad + symCellW;
    svg << "    <line x1=\"" << curX << "\" y1=\"" << pad << "\" x2=\"" << curX << "\" y2=\""
        << (pad + rowH) << "\"/>\n";

    const double textY = pad + rowH * 0.72;
    svg << "  </g>\n"
        << "  <text x=\"" << (pad + symCellW * 0.5) << "\" y=\"" << textY
        << "\" font-family=\"osifont, sans-serif\" font-size=\"4.5\" text-anchor=\"middle\" "
           "fill=\"#000000\">"
        << xmlEscape(characteristicSymbolString(spec.characteristic)) << "</text>\n"
        << "  <text x=\"" << (curX + tolCellW * 0.5) << "\" y=\"" << textY
        << "\" font-family=\"osifont, sans-serif\" font-size=\"3.8\" text-anchor=\"middle\" "
           "fill=\"#000000\">"
        << xmlEscape(tolText) << "</text>\n";

    curX += tolCellW;
    for (const auto& dc : datums) {
        svg << "  <line x1=\"" << curX << "\" y1=\"" << pad << "\" x2=\"" << curX << "\" y2=\""
            << (pad + rowH) << "\" stroke=\"#000000\" stroke-width=\"0.35\"/>\n"
            << "  <text x=\"" << (curX + dc.width * 0.5) << "\" y=\"" << textY
            << "\" font-family=\"osifont, sans-serif\" font-size=\"3.8\" font-weight=\"bold\" "
               "text-anchor=\"middle\" fill=\"#000000\">"
            << xmlEscape(dc.text) << "</text>\n";
        curX += dc.width;
    }

    svg << "</svg>\n";
    return svg.str();
}

TechDraw::DrawViewSymbol* DraftingTools::createDatumSymbolOnPage(
    TechDraw::DrawPage* page,
    const DatumSymbolSpec& spec,
    double pageX,
    double pageY,
    App::DocumentObject* ownerView
)
{
    if (!page || !page->getDocument()) {
        return nullptr;
    }
    App::Document* doc = page->getDocument();
    auto* sym = doc->addObject<TechDraw::DrawViewSymbol>("DatumSymbol");
    if (!sym) {
        return nullptr;
    }

    const std::string letter = spec.letter.empty() ? "A" : spec.letter;
    sym->Label.setValue("Datum " + letter);
    sym->Symbol.setValue(buildDatumFeatureSvg(spec));
    sym->X.setValue(pageX);
    sym->Y.setValue(pageY);
    if (ownerView) {
        sym->Owner.setValue(ownerView);
    }

    if (auto* pLetter = ensureDynamicProp<App::PropertyString>(
            sym,
            "App::PropertyString",
            "DatumLetter",
            "Datum Symbol",
            "Datum feature identification letter"
        )) {
        pLetter->setValue(letter);
    }
    if (auto* pFilled = ensureDynamicProp<App::PropertyBool>(
            sym,
            "App::PropertyBool",
            "FilledTriangle",
            "Datum Symbol",
            "Filled datum triangle"
        )) {
        pFilled->setValue(spec.filledTriangle);
    }

    page->addView(sym, false);
    sym->recomputeFeature();
    return sym;
}

TechDraw::DrawViewSymbol* DraftingTools::createGdtFrameOnPage(
    TechDraw::DrawPage* page,
    const FeatureControlFrameSpec& spec,
    double pageX,
    double pageY,
    App::DocumentObject* ownerView
)
{
    if (!page || !page->getDocument()) {
        return nullptr;
    }
    App::Document* doc = page->getDocument();
    auto* sym = doc->addObject<TechDraw::DrawViewSymbol>("GDTFrame");
    if (!sym) {
        return nullptr;
    }

    sym->Label.setValue("GD&T " + characteristicSymbolString(spec.characteristic));
    sym->Symbol.setValue(buildFeatureControlFrameSvg(spec));
    sym->X.setValue(pageX);
    sym->Y.setValue(pageY);
    if (ownerView) {
        sym->Owner.setValue(ownerView);
    }

    if (auto* pChar = ensureDynamicProp<App::PropertyString>(
            sym,
            "App::PropertyString",
            "GdtCharacteristicSymbol",
            "GD&T Frame",
            "Geometric characteristic symbol"
        )) {
        pChar->setValue(characteristicSymbolString(spec.characteristic));
    }
    if (auto* pDia = ensureDynamicProp<App::PropertyBool>(
            sym,
            "App::PropertyBool",
            "DiameterZone",
            "GD&T Frame",
            "Cylindrical diameter tolerance zone"
        )) {
        pDia->setValue(spec.diameterZone);
    }
    if (auto* pTol = ensureDynamicProp<App::PropertyString>(
            sym,
            "App::PropertyString",
            "ToleranceValue",
            "GD&T Frame",
            "Tolerance zone width"
        )) {
        pTol->setValue(spec.toleranceValue);
    }
    if (auto* pDA = ensureDynamicProp<App::PropertyString>(
            sym,
            "App::PropertyString",
            "DatumA",
            "GD&T Frame",
            "Primary datum reference"
        )) {
        pDA->setValue(spec.datumA);
    }
    if (auto* pDB = ensureDynamicProp<App::PropertyString>(
            sym,
            "App::PropertyString",
            "DatumB",
            "GD&T Frame",
            "Secondary datum reference"
        )) {
        pDB->setValue(spec.datumB);
    }
    if (auto* pDC = ensureDynamicProp<App::PropertyString>(
            sym,
            "App::PropertyString",
            "DatumC",
            "GD&T Frame",
            "Tertiary datum reference"
        )) {
        pDC->setValue(spec.datumC);
    }

    page->addView(sym, false);
    sym->recomputeFeature();
    return sym;
}

//===========================================================================
// Parametric Hole & Thread Callout
//===========================================================================

std::string DraftingTools::formatHoleCalloutText(const HoleCalloutInfo& info)
{
    std::ostringstream out;
    if (info.count > 1) {
        out << info.count << "X ";
    }

    if (info.threaded && !info.threadDesignation.empty()) {
        out << info.threadDesignation;
    }
    else {
        out << "Ø" << formatCleanNumber(std::max(0.0, info.diameterMm));
    }

    if (info.throughAll) {
        out << " THRU";
    }
    else if (info.depthMm > 0.0) {
        out << " ↧ " << formatCleanNumber(info.depthMm);
    }

    if (info.hasCounterbore && info.counterboreDiameterMm > 0.0) {
        out << " | ⌴ Ø" << formatCleanNumber(info.counterboreDiameterMm);
        if (info.counterboreDepthMm > 0.0) {
            out << " ↧ " << formatCleanNumber(info.counterboreDepthMm);
        }
    }
    else if (info.hasCountersink && info.countersinkDiameterMm > 0.0) {
        out << " | ⌵ Ø" << formatCleanNumber(info.countersinkDiameterMm) << " × "
            << formatCleanNumber(info.countersinkAngleDeg, 0) << "°";
    }

    return out.str();
}

HoleCalloutInfo DraftingTools::extractHoleCalloutFromFeature(const App::DocumentObject* holeFeature)
{
    HoleCalloutInfo info;
    if (!holeFeature) {
        return info;
    }

    info.count = countHoleInstancesInProfile(holeFeature);
    info.diameterMm = getFloatProp(holeFeature, "Diameter", 6.0);
    info.threaded = getBoolProp(holeFeature, "Threaded", false);

    const std::string depthType = getEnumOrStringProp(holeFeature, "DepthType");
    info.throughAll = (depthType == "ThroughAll" || depthType.empty());
    info.depthMm = getFloatProp(holeFeature, "Depth", 0.0);

    if (info.threaded) {
        std::string threadSize = getEnumOrStringProp(holeFeature, "ThreadSize");
        const std::string threadClass = getEnumOrStringProp(holeFeature, "ThreadClass");
        if (threadSize.empty() || threadSize == "None") {
            const double td = getFloatProp(holeFeature, "ThreadDiameter", info.diameterMm);
            threadSize = "M" + formatCleanNumber(td);
        }
        if (!threadClass.empty() && threadClass != "None") {
            threadSize += " - " + threadClass;
        }
        info.threadDesignation = threadSize;

        const std::string threadDepthType = getEnumOrStringProp(holeFeature, "ThreadDepthType");
        if (threadDepthType == "Dimension") {
            info.threadDepthMm = getFloatProp(holeFeature, "ThreadDepth", info.depthMm);
        }
    }

    const std::string cutType = getEnumOrStringProp(holeFeature, "HoleCutType");
    if (cutType == "Counterbore") {
        info.hasCounterbore = true;
        info.counterboreDiameterMm = getFloatProp(holeFeature, "HoleCutDiameter", 0.0);
        info.counterboreDepthMm = getFloatProp(holeFeature, "HoleCutDepth", 0.0);
    }
    else if (cutType == "Countersink" || cutType == "Counterdrill") {
        info.hasCountersink = true;
        info.countersinkDiameterMm = getFloatProp(holeFeature, "HoleCutDiameter", 0.0);
        info.countersinkAngleDeg = getFloatProp(holeFeature, "HoleCutCountersinkAngle", 90.0);
    }

    info.formattedCallout = formatHoleCalloutText(info);
    return info;
}

HoleCalloutInfo DraftingTools::inspectViewForHoleCallout(
    const TechDraw::DrawViewPart* viewPart,
    const std::string& subElementName
)
{
    if (!viewPart) {
        return {};
    }

    const double viewScale = std::max(1e-6, viewPart->getScale());

    // 1. Resolve the clicked 2D circular/arc edge (or first visible circle if none selected)
    TechDraw::BaseGeomPtr targetGeom;
    if (!subElementName.empty()) {
        targetGeom = const_cast<TechDraw::DrawViewPart*>(viewPart)->getEdge(subElementName);
    }
    if (!targetGeom) {
        for (const auto& geom : viewPart->getEdgeGeometry()) {
            if (geom && geom->getHlrVisible()
                && (geom->getGeomType() == TechDraw::GeomType::CIRCLE
                    || geom->getGeomType() == TechDraw::GeomType::ARCOFCIRCLE)) {
                targetGeom = geom;
                break;
            }
        }
    }

    // Count unique circular hole centers with the same radius (deduplicating concentric edges)
    int uniqueSameRadiusCount = 0;
    double targetDiamMm = 0.0;
    if (auto circleGeom = std::dynamic_pointer_cast<TechDraw::Circle>(targetGeom)) {
        targetDiamMm = (circleGeom->radius * 2.0) / viewScale;
        std::vector<Base::Vector3d> uniqueCenters;
        for (const auto& geom : viewPart->getEdgeGeometry()) {
            if (!geom || !geom->getHlrVisible()) {
                continue;
            }
            if (auto c = std::dynamic_pointer_cast<TechDraw::Circle>(geom)) {
                if (std::abs(c->radius - circleGeom->radius) <= std::max(0.05 * viewScale, 1e-2)) {
                    bool seen = false;
                    for (const auto& prev : uniqueCenters) {
                        if (std::hypot(prev.x - c->center.x, prev.y - c->center.y)
                            <= std::max(0.2 * viewScale, 0.05)) {
                            seen = true;
                            break;
                        }
                    }
                    if (!seen) {
                        uniqueCenters.push_back(c->center);
                    }
                }
            }
        }
        uniqueSameRadiusCount = static_cast<int>(uniqueCenters.size());
    }

    // 2. Search 3D source hierarchy for a matching PartDesign::Hole feature
    const Base::Type holeType = Base::Type::fromName("PartDesign::Hole");
    const App::DocumentObject* matchedHoleObj = nullptr;
    const App::DocumentObject* firstHoleObj = nullptr;
    if (!holeType.isBad()) {
        std::set<const App::DocumentObject*> scanned;
        for (const App::DocumentObject* src : viewPart->getAllSources()) {
            if (!src) {
                continue;
            }
            std::vector<App::DocumentObject*> candidates = src->getOutListRecursive();
            candidates.push_back(const_cast<App::DocumentObject*>(src));
            for (const App::DocumentObject* obj : candidates) {
                if (!obj || !scanned.insert(obj).second || !obj->isDerivedFrom(holeType)) {
                    continue;
                }
                if (!firstHoleObj) {
                    firstHoleObj = obj;
                }
                if (targetDiamMm > 0.0) {
                    const HoleCalloutInfo probe = extractHoleCalloutFromFeature(obj);
                    if (std::abs(probe.diameterMm - targetDiamMm) < 0.25
                        || (probe.hasCounterbore
                            && std::abs(probe.counterboreDiameterMm - targetDiamMm) < 0.25)
                        || (probe.hasCountersink
                            && std::abs(probe.countersinkDiameterMm - targetDiamMm) < 0.25)) {
                        matchedHoleObj = obj;
                        break;
                    }
                }
            }
            if (matchedHoleObj) {
                break;
            }
        }
    }

    if (const App::DocumentObject* holeObj = matchedHoleObj ? matchedHoleObj : (targetDiamMm <= 0.0 ? firstHoleObj : nullptr)) {
        HoleCalloutInfo info = extractHoleCalloutFromFeature(holeObj);
        if (uniqueSameRadiusCount > info.count) {
            info.count = uniqueSameRadiusCount;
            info.formattedCallout = formatHoleCalloutText(info);
        }
        return info;
    }

    // 3. Fallback: build callout directly from the clicked circular 2D edge
    HoleCalloutInfo info;
    info.throughAll = true;
    if (targetDiamMm > 0.0) {
        info.diameterMm = targetDiamMm;
        info.count = std::max(1, uniqueSameRadiusCount);
    }
    else {
        info.diameterMm = 10.0;
    }

    info.formattedCallout = formatHoleCalloutText(info);
    return info;
}

bool DraftingTools::computeHoleCalloutAnchor(
    const TechDraw::DrawViewPart* viewPart,
    const std::string& subElementName,
    double& originViewMmX,
    double& originViewMmY,
    double& bubbleViewMmX,
    double& bubbleViewMmY
)
{
    if (!viewPart) {
        return false;
    }

    TechDraw::BaseGeomPtr targetGeom;
    if (!subElementName.empty()) {
        targetGeom = const_cast<TechDraw::DrawViewPart*>(viewPart)->getEdge(subElementName);
    }
    if (!targetGeom) {
        for (const auto& geom : viewPart->getEdgeGeometry()) {
            if (geom && geom->getHlrVisible()
                && (geom->getGeomType() == TechDraw::GeomType::CIRCLE
                    || geom->getGeomType() == TechDraw::GeomType::ARCOFCIRCLE)) {
                targetGeom = geom;
                break;
            }
        }
    }

    auto circleGeom = std::dynamic_pointer_cast<TechDraw::Circle>(targetGeom);
    if (!circleGeom) {
        return false;
    }

    // TechDraw projected edges have +Y downward; balloon view-local coordinates have +Y upward.
    const double cx = circleGeom->center.x;
    const double cy = -circleGeom->center.y;
    const double r = std::max(0.5, circleGeom->radius);

    // Point leader outward from view center (defaulting to upper-right 45 deg for centered holes)
    double ux = (std::abs(cx) > 1e-2 || std::abs(cy) > 1e-2) ? cx : 1.0;
    double uy = (std::abs(cx) > 1e-2 || std::abs(cy) > 1e-2) ? cy : 1.0;
    const double len = std::hypot(ux, uy);
    ux = (len > 1e-6) ? (ux / len) : 0.70710678;
    uy = (len > 1e-6) ? (uy / len) : 0.70710678;

    originViewMmX = cx + ux * r;
    originViewMmY = cy + uy * r;

    // Ensure the callout label lands clearly outside the view's projected outline
    const double scale = std::max(0.05, viewPart->getScale());
    const double halfW = (viewPart->getBoxX() / scale) * 0.5;
    const double halfH = (viewPart->getBoxY() / scale) * 0.5;
    double leaderLen = std::max(24.0, std::max(halfW, halfH) * 0.45);
    if (std::abs(ux) > 1e-3 && halfW > 0.0) {
        const double clearX = (halfW + 14.0 - std::abs(originViewMmX)) / std::abs(ux);
        leaderLen = std::max(leaderLen, clearX);
    }
    if (std::abs(uy) > 1e-3 && halfH > 0.0) {
        const double clearY = (halfH + 10.0 - std::abs(originViewMmY)) / std::abs(uy);
        leaderLen = std::max(leaderLen, clearY);
    }
    bubbleViewMmX = originViewMmX + ux * leaderLen;
    bubbleViewMmY = originViewMmY + uy * leaderLen;
    return true;
}

TechDraw::DrawViewBalloon* DraftingTools::createHoleCalloutOnPage(
    TechDraw::DrawPage* page,
    TechDraw::DrawViewPart* viewPart,
    const std::string& subElementName,
    double originViewMmX,
    double originViewMmY,
    double bubbleViewMmX,
    double bubbleViewMmY
)
{
    if (!page || !viewPart || !page->getDocument()) {
        return nullptr;
    }

    const HoleCalloutInfo info = inspectViewForHoleCallout(viewPart, subElementName);
    App::Document* doc = page->getDocument();

    auto* callout = doc->addObject<TechDraw::DrawViewBalloon>("HoleCallout");
    if (!callout) {
        return nullptr;
    }

    callout->Label.setValue("Hole Callout");
    callout->SourceView.setValue(viewPart);
    callout->BubbleShape.setValue("None");
    callout->EndType.setValue("Filled Arrow");
    callout->OriginX.setValue(originViewMmX);
    callout->OriginY.setValue(originViewMmY);
    callout->X.setValue(bubbleViewMmX);
    callout->Y.setValue(bubbleViewMmY);
    callout->Text.setValue(info.formattedCallout);

    if (auto* pType = ensureDynamicProp<App::PropertyString>(
            callout,
            "App::PropertyString",
            "CalloutType",
            "Hole Callout",
            "Parametric callout type"
        )) {
        pType->setValue("HoleCallout");
    }

    page->addView(callout, false);
    callout->recomputeFeature();
    return callout;
}

//===========================================================================
// Assembly BOM Table, Linked Balloons & Magnetic Lines
//===========================================================================

std::vector<BomRowEntry> DraftingTools::collectBomEntries(
    App::Document* doc,
    App::DocumentObject* sourceOrBom
)
{
    std::vector<BomRowEntry> rows;
    if (!doc) {
        return rows;
    }

    // 1. Check if sourceOrBom (or an object in doc) is already a Spreadsheet::Sheet / Assembly::BomObject
    Spreadsheet::Sheet* bomSheet = dynamic_cast<Spreadsheet::Sheet*>(sourceOrBom);
    if (!bomSheet) {
        const Base::Type asmBomType = Base::Type::fromName("Assembly::BomObject");
        if (!asmBomType.isBad()) {
            auto bomObjs = doc->getObjectsOfType(asmBomType);
            if (!bomObjs.empty()) {
                bomSheet = dynamic_cast<Spreadsheet::Sheet*>(bomObjs.front());
            }
        }
    }

    if (bomSheet) {
        auto readCellText = [bomSheet](int row, int col) -> std::string {
            const Spreadsheet::Cell* cell = bomSheet->getCell(App::CellAddress(row, col));
            if (!cell) {
                return {};
            }
            std::string val;
            if (cell->getStringContent(val)) {
                if (!val.empty() && val.front() == '\'') {
                    val.erase(0, 1);
                }
                return val;
            }
            return {};
        };

        int idxCol = 0;
        int nameCol = 1;
        int descCol = 2;
        int qtyCol = -1;
        for (int c = 0; c < 10; ++c) {
            const std::string hdr = readCellText(0, c);
            if (hdr.empty()) {
                continue;
            }
            if (hdr == "Index" || hdr == "Item" || hdr == "ITEM" || hdr == "ITEM NO.") {
                idxCol = c;
            }
            else if (hdr == "Name" || hdr == "Part Number" || hdr == "PART NUMBER") {
                nameCol = c;
            }
            else if (hdr == "Description" || hdr == "DESCRIPTION") {
                descCol = c;
            }
            else if (hdr == "Quantity" || hdr == "QTY" || hdr == "QTY." || hdr == "Qty") {
                qtyCol = c;
            }
        }

        for (int r = 1; r < 200; ++r) {
            const std::string itemStr = readCellText(r, idxCol);
            const std::string nameStr = readCellText(r, nameCol);
            if (itemStr.empty() && nameStr.empty()) {
                break;
            }
            BomRowEntry entry;
            entry.itemNumber = itemStr.empty() ? std::to_string(r) : itemStr;
            entry.partNumber = nameStr;
            entry.description = (descCol >= 0) ? readCellText(r, descCol) : nameStr;
            if (qtyCol >= 0) {
                try {
                    entry.quantity = std::max(1, std::stoi(readCellText(r, qtyCol)));
                }
                catch (...) {
                    entry.quantity = 1;
                }
            }
            for (App::DocumentObject* obj : doc->getObjects()) {
                if (obj && (obj->Label.getStrValue() == nameStr || obj->getNameInDocument() == nameStr)) {
                    entry.sourceObject = obj;
                    entry.material = extractObjectMaterial(obj);
                    break;
                }
            }
            rows.push_back(std::move(entry));
        }
        if (!rows.empty()) {
            return rows;
        }
    }

    // 2. Otherwise inspect 3D hierarchy (Assembly container, App::Part, PartDesign::Body, or top-level Part::Features)
    const Base::Type bodyType = Base::Type::fromName("PartDesign::Body");
    auto isBodyObject = [&bodyType](const App::DocumentObject* o) {
        return o && !bodyType.isBad() && o->isDerivedFrom(bodyType);
    };
    auto isInternalBodyFeature = [&isBodyObject](const App::DocumentObject* o) {
        if (!o || isBodyObject(o)) {
            return false;
        }
        App::DocumentObject* parent = App::GeoFeatureGroupExtension::getGroupOfObject(o);
        return isBodyObject(parent);
    };
    auto isBomEligiblePart = [&isInternalBodyFeature](const App::DocumentObject* o) {
        if (!o || o->isDerivedFrom<TechDraw::DrawPage>() || o->isDerivedFrom<TechDraw::DrawView>()
            || o->isDerivedFrom<TechDraw::DrawTemplate>()
            || o->isDerivedFrom<Spreadsheet::Sheet>()
            || o->isDerivedFrom<Part::Part2DObject>()) {
            return false;
        }
        if (isInternalBodyFeature(o)) {
            return false;
        }
        if (std::string(o->getNameInDocument()).rfind("BreakSpan", 0) == 0) {
            return false;
        }
        return o->isDerivedFrom<App::Part>() || o->isDerivedFrom<Part::Feature>()
            || o->isDerivedFrom<App::Link>();
    };

    std::vector<App::DocumentObject*> candidates;
    if (sourceOrBom && !sourceOrBom->isDerivedFrom<TechDraw::DrawPage>()
        && !sourceOrBom->isDerivedFrom<TechDraw::DrawView>()) {
        // Expand Assembly / App::Part containers into their child parts,
        // but treat a PartDesign::Body as a single indivisible manufactured part.
        if (!isBodyObject(sourceOrBom)) {
            if (auto* groupProp
                = dynamic_cast<App::PropertyLinkList*>(sourceOrBom->getPropertyByName("Group"))) {
                for (App::DocumentObject* child : groupProp->getValues()) {
                    if (isBomEligiblePart(child)) {
                        candidates.push_back(child);
                    }
                }
            }
        }
        if (candidates.empty() && isBomEligiblePart(sourceOrBom)) {
            candidates.push_back(sourceOrBom);
        }
    }
    else {
        for (App::DocumentObject* obj : doc->getObjects()) {
            if (!isBomEligiblePart(obj)) {
                continue;
            }
            // Skip child parts that are already owned by an App::Part/Assembly container if we list top-level
            App::DocumentObject* ownerGroup = App::GeoFeatureGroupExtension::getGroupOfObject(obj);
            if (ownerGroup && ownerGroup->isDerivedFrom<App::Part>()) {
                continue;
            }
            candidates.push_back(obj);
        }
    }

    for (App::DocumentObject* rawObj : candidates) {
        App::DocumentObject* target = unwrapLinkTarget(rawObj);
        if (!target) {
            continue;
        }
        auto it = std::find_if(rows.begin(), rows.end(), [target](const BomRowEntry& e) {
            return e.sourceObject == target;
        });
        if (it != rows.end()) {
            it->quantity += 1;
            continue;
        }

        BomRowEntry entry;
        entry.itemNumber = std::to_string(rows.size() + 1);
        entry.partNumber = target->Label.getStrValue();
        entry.description = extractObjectDescription(target);
        entry.material = extractObjectMaterial(target);
        entry.quantity = 1;
        entry.sourceObject = target;
        rows.push_back(std::move(entry));
    }

    return rows;
}

TechDraw::DrawViewSpreadsheet* DraftingTools::createOrUpdateBomTableOnPage(
    TechDraw::DrawPage* page,
    App::DocumentObject* sourceOrBom
)
{
    if (!page || !page->getDocument()) {
        return nullptr;
    }

    App::Document* doc = page->getDocument();
    const std::vector<BomRowEntry> rows = collectBomEntries(doc, sourceOrBom);

    // Find or create a backing Spreadsheet::Sheet for the BOM
    Spreadsheet::Sheet* bomSheet = dynamic_cast<Spreadsheet::Sheet*>(sourceOrBom);
    if (!bomSheet) {
        for (App::DocumentObject* obj : doc->getObjectsOfType(Spreadsheet::Sheet::getClassTypeId())) {
            if (obj && std::string(obj->getNameInDocument()) == "BOM_Spreadsheet") {
                bomSheet = dynamic_cast<Spreadsheet::Sheet*>(obj);
                break;
            }
        }
    }
    if (!bomSheet) {
        bomSheet = doc->addObject<Spreadsheet::Sheet>("BOM_Spreadsheet");
        if (!bomSheet) {
            return nullptr;
        }
        bomSheet->Label.setValue("Bill of Materials");
    }

    // Populate clean SolidWorks / ISO engineering BOM columns:
    // ITEM NO. | PART NUMBER | DESCRIPTION | MATERIAL | QTY.
    bomSheet->clearAll();
    bomSheet->setCell(App::CellAddress(0, 0), "'ITEM NO.");
    bomSheet->setCell(App::CellAddress(0, 1), "'PART NUMBER");
    bomSheet->setCell(App::CellAddress(0, 2), "'DESCRIPTION");
    bomSheet->setCell(App::CellAddress(0, 3), "'MATERIAL");
    bomSheet->setCell(App::CellAddress(0, 4), "'QTY.");

    int lastRow = 1;
    if (rows.empty()) {
        bomSheet->setCell(App::CellAddress(1, 0), "'1");
        bomSheet->setCell(App::CellAddress(1, 1), ("'" + doc->Label.getStrValue()).c_str());
        bomSheet->setCell(App::CellAddress(1, 2), "'Part");
        bomSheet->setCell(App::CellAddress(1, 3), "'-");
        bomSheet->setCell(App::CellAddress(1, 4), "'1");
        lastRow = 2;
    }
    else {
        for (std::size_t i = 0; i < rows.size(); ++i) {
            const int r = static_cast<int>(i) + 1;
            const auto& row = rows[i];
            bomSheet->setCell(App::CellAddress(r, 0), ("'" + row.itemNumber).c_str());
            bomSheet->setCell(App::CellAddress(r, 1), ("'" + row.partNumber).c_str());
            bomSheet->setCell(
                App::CellAddress(r, 2),
                ("'" + (row.description.empty() ? row.partNumber : row.description)).c_str()
            );
            bomSheet->setCell(
                App::CellAddress(r, 3),
                ("'" + (row.material.empty() ? std::string("-") : row.material)).c_str()
            );
            bomSheet->setCell(App::CellAddress(r, 4), ("'" + std::to_string(row.quantity)).c_str());
            lastRow = r + 1;
        }
    }

    // Apply balanced engineering column widths and row heights
    constexpr int kColWidths[5] = {78, 195, 235, 145, 68};
    constexpr int kHeaderRowH = 34;
    constexpr int kDataRowH = 28;
    int totalPxW = 0;
    for (int c = 0; c < 5; ++c) {
        bomSheet->setColumnWidth(c, kColWidths[c]);
        totalPxW += kColWidths[c];
    }
    bomSheet->setRowHeight(0, kHeaderRowH);

    const Base::Color headerBg(0.89f, 0.92f, 0.96f, 1.0f);  // SolidWorks cool slate header #E3EBF5
    const Base::Color headerFg(0.08f, 0.13f, 0.21f, 1.0f);  // Deep engineering slate #142136
    const Base::Color rowEvenBg(1.0f, 1.0f, 1.0f, 1.0f);    // Pure white
    const Base::Color rowOddBg(0.968f, 0.976f, 0.988f, 1.0f);  // Subtle alternating tint #F7F9FC
    const Base::Color bodyFg(0.067f, 0.094f, 0.153f, 1.0f);    // Crisp charcoal #111827

    const std::set<std::string> boldStyle {"bold"};
    for (int c = 0; c < 5; ++c) {
        const App::CellAddress addr(0, c);
        bomSheet->setStyle(addr, boldStyle);
        bomSheet->setBackground(addr, headerBg);
        bomSheet->setForeground(addr, headerFg);
        bomSheet->setAlignment(
            addr,
            Spreadsheet::Cell::ALIGNMENT_HCENTER | Spreadsheet::Cell::ALIGNMENT_VCENTER
        );
    }

    int totalPxH = kHeaderRowH;
    for (int r = 1; r < lastRow; ++r) {
        bomSheet->setRowHeight(r, kDataRowH);
        totalPxH += kDataRowH;
        const Base::Color& rowBg = (r % 2 == 0) ? rowOddBg : rowEvenBg;
        for (int c = 0; c < 5; ++c) {
            const App::CellAddress addr(r, c);
            bomSheet->setBackground(addr, rowBg);
            bomSheet->setForeground(addr, bodyFg);
            const int hAlign = (c == 0 || c == 4) ? Spreadsheet::Cell::ALIGNMENT_HCENTER
                                                  : Spreadsheet::Cell::ALIGNMENT_LEFT;
            bomSheet->setAlignment(addr, hAlign | Spreadsheet::Cell::ALIGNMENT_VCENTER);
        }
    }
    bomSheet->recomputeFeature();

    // Find or create the DrawViewSpreadsheet on this page
    TechDraw::DrawViewSpreadsheet* tableView = nullptr;
    for (App::DocumentObject* v : page->Views.getValues()) {
        if (auto* sv = dynamic_cast<TechDraw::DrawViewSpreadsheet*>(v)) {
            if (sv->Source.getValue() == bomSheet) {
                tableView = sv;
                break;
            }
        }
    }

    // ViewProviderSpreadsheet uses 96 DPI px/mm (3.78 px/mm) scaling:
    // 721 px * (0.80 / 3.78) = ~152.6 mm wide, 13 px text -> ~2.75 mm ISO lettering.
    constexpr double kBomScale = 0.80;
    constexpr double kPxPerMm = 3.78;
    if (!tableView) {
        tableView = doc->addObject<TechDraw::DrawViewSpreadsheet>("BOMTable");
        if (!tableView) {
            return nullptr;
        }
        tableView->Label.setValue("Bill of Materials");
        tableView->Source.setValue(bomSheet);
        tableView->ScaleType.setValue("Custom");
        tableView->Scale.setValue(kBomScale);
        tableView->TextSize.setValue(13.0);
        tableView->LineWidth.setValue(0.55);
        tableView->TextColor.setValue(Base::Color(0.11f, 0.16f, 0.23f, 1.0f));

        // SolidWorks Top-Right BOM Anchor inside ISO/ASME sheet border margin
        double pageW = 420.0;
        double pageH = 297.0;
        if (page->Template.getValue()) {
            pageW = page->getPageWidth();
            pageH = page->getPageHeight();
        }
        const double tableWidthMm = (static_cast<double>(totalPxW) * kBomScale) / kPxPerMm;
        const double tableHeightMm = (static_cast<double>(totalPxH) * kBomScale) / kPxPerMm;
        constexpr double kBorderMarginMm = 16.0;
        tableView->X.setValue(std::max(tableWidthMm * 0.5 + kBorderMarginMm,
                                       pageW - kBorderMarginMm - tableWidthMm * 0.5));
        tableView->Y.setValue(std::max(tableHeightMm * 0.5 + kBorderMarginMm,
                                       pageH - kBorderMarginMm - tableHeightMm * 0.5));
        page->addView(tableView, false);
    }

    tableView->CellStart.setValue("A1");
    tableView->CellEnd.setValue("E" + std::to_string(std::max(2, lastRow)));
    tableView->recomputeFeature();
    return tableView;
}

std::string DraftingTools::resolveBomItemNumber(
    App::Document* doc,
    const App::DocumentObject* componentOrView,
    const std::vector<BomRowEntry>& entries
)
{
    if (!doc || !componentOrView) {
        return "1";
    }

    const std::vector<BomRowEntry> bom = entries.empty() ? collectBomEntries(doc) : entries;
    if (bom.empty()) {
        return "1";
    }

    const App::DocumentObject* target = componentOrView;
    if (auto* dvp = dynamic_cast<const TechDraw::DrawViewPart*>(componentOrView)) {
        const auto srcs = dvp->getAllSources();
        if (!srcs.empty() && srcs.front()) {
            target = srcs.front();
        }
    }
    if (auto* link = dynamic_cast<const App::Link*>(target)) {
        if (const App::DocumentObject* linked = link->getLinkedObject(true)) {
            target = linked;
        }
    }

    for (const auto& row : bom) {
        if (row.sourceObject == target || row.partNumber == target->Label.getStrValue()
            || row.partNumber == target->getNameInDocument()) {
            return row.itemNumber;
        }
    }
    return bom.front().itemNumber;
}

std::vector<TechDraw::DrawViewBalloon*> DraftingTools::createAutoBalloonsForView(
    TechDraw::DrawPage* page,
    TechDraw::DrawViewPart* viewPart
)
{
    std::vector<TechDraw::DrawViewBalloon*> created;
    if (!page || !viewPart || !page->getDocument()) {
        return created;
    }

    App::Document* doc = page->getDocument();
    const auto sources = viewPart->getAllSources();
    App::DocumentObject* singleContainer = (sources.size() == 1) ? sources.front() : nullptr;

    // If a BOM_Spreadsheet or Assembly::BomObject already exists in doc, prefer it;
    // otherwise collect across all view sources (or single container hierarchy).
    Spreadsheet::Sheet* existingBom = nullptr;
    for (App::DocumentObject* obj : doc->getObjectsOfType(Spreadsheet::Sheet::getClassTypeId())) {
        if (obj && std::string(obj->getNameInDocument()) == "BOM_Spreadsheet") {
            existingBom = dynamic_cast<Spreadsheet::Sheet*>(obj);
            break;
        }
    }

    std::vector<BomRowEntry> bom = collectBomEntries(
        doc,
        existingBom ? static_cast<App::DocumentObject*>(existingBom) : singleContainer
    );
    if (bom.empty() && !sources.empty() && sources.front()) {
        BomRowEntry single;
        single.itemNumber = "1";
        single.partNumber = sources.front()->Label.getStrValue();
        single.sourceObject = sources.front();
        bom.push_back(single);
    }
    if (bom.empty()) {
        return created;
    }

    const double scale = std::max(1e-6, viewPart->getScale());
    const double halfW = std::max(12.0, (viewPart->getBoxX() / scale) * 0.5);
    const double halfH = std::max(12.0, (viewPart->getBoxY() / scale) * 0.5);
    const double margin = 14.0;

    // Collect candidate anchor vertices around the view perimeter
    const auto& verts = viewPart->getVertexGeometry();

    const std::size_t count = bom.size();
    for (std::size_t i = 0; i < count; ++i) {
        const double angle = (2.0 * std::numbers::pi * static_cast<double>(i))
            / static_cast<double>(std::max<std::size_t>(1, count))
            + (std::numbers::pi / 4.0);

        double originX = std::cos(angle) * (halfW * 0.55);
        double originY = std::sin(angle) * (halfH * 0.55);
        if (!verts.empty()) {
            const auto& v = verts[i % verts.size()];
            if (v) {
                originX = v->x() / scale;
                // TechDraw vertex geometry has inverted Y
                originY = -v->y() / scale;
            }
        }

        const double bubbleX = std::cos(angle) * (halfW + margin);
        const double bubbleY = std::sin(angle) * (halfH + margin);

        auto* balloon = doc->addObject<TechDraw::DrawViewBalloon>("Balloon");
        if (!balloon) {
            continue;
        }
        balloon->Label.setValue("Balloon " + bom[i].itemNumber);
        balloon->SourceView.setValue(viewPart);
        balloon->Text.setValue(bom[i].itemNumber);
        balloon->BubbleShape.setValue("Circular");
        balloon->OriginX.setValue(originX);
        balloon->OriginY.setValue(originY);
        balloon->X.setValue(bubbleX);
        balloon->Y.setValue(bubbleY);

        if (auto* pItem = ensureDynamicProp<App::PropertyString>(
                balloon,
                "App::PropertyString",
                "BomItemNumber",
                "Balloon",
                "Linked BOM Item Number"
            )) {
            pItem->setValue(bom[i].itemNumber);
        }

        page->addView(balloon, false);
        balloon->recomputeFeature();
        created.push_back(balloon);
    }

    if (created.size() > 1) {
        // Snap auto-balloons onto a neat horizontal magnetic line above the view
        alignBalloonsOnMagneticLine(
            created,
            Base::Vector3d(-halfW, halfH + margin, 0.0),
            Base::Vector3d(halfW, halfH + margin, 0.0)
        );
    }

    return created;
}

void DraftingTools::alignBalloonsOnMagneticLine(
    const std::vector<TechDraw::DrawViewBalloon*>& balloons,
    const Base::Vector3d& startViewMm,
    const Base::Vector3d& endViewMm
)
{
    if (balloons.empty()) {
        return;
    }

    if (balloons.size() == 1) {
        balloons.front()->X.setValue(startViewMm.x);
        balloons.front()->Y.setValue(startViewMm.y);
        return;
    }

    // Sort balloons along the magnetic line direction so leaders don't cross needlessly
    const Base::Vector3d lineVec = endViewMm - startViewMm;
    std::vector<TechDraw::DrawViewBalloon*> ordered = balloons;
    std::sort(
        ordered.begin(),
        ordered.end(),
        [&startViewMm, &lineVec](TechDraw::DrawViewBalloon* a, TechDraw::DrawViewBalloon* b) {
            if (!a || !b) {
                return a < b;
            }
            const Base::Vector3d pa(a->OriginX.getValue(), a->OriginY.getValue(), 0.0);
            const Base::Vector3d pb(b->OriginX.getValue(), b->OriginY.getValue(), 0.0);
            return ((pa - startViewMm) * lineVec) < ((pb - startViewMm) * lineVec);
        }
    );

    const std::size_t n = ordered.size();
    for (std::size_t i = 0; i < n; ++i) {
        TechDraw::DrawViewBalloon* b = ordered[i];
        if (!b) {
            continue;
        }
        const double t = static_cast<double>(i) / static_cast<double>(n - 1);
        const Base::Vector3d pos = startViewMm + lineVec * t;
        b->X.setValue(pos.x);
        b->Y.setValue(pos.y);

        if (auto* pStart = ensureDynamicProp<App::PropertyVector>(
                b,
                "App::PropertyVector",
                "MagneticLineStart",
                "Magnetic Line",
                "Start point of magnetic balloon alignment line (view mm)"
            )) {
            pStart->setValue(startViewMm);
        }
        if (auto* pEnd = ensureDynamicProp<App::PropertyVector>(
                b,
                "App::PropertyVector",
                "MagneticLineEnd",
                "Magnetic Line",
                "End point of magnetic balloon alignment line (view mm)"
            )) {
            pEnd->setValue(endViewMm);
        }
        b->recomputeFeature();
    }
}

//===========================================================================
// Hole Table & Revision Table (SolidWorks / ISO Engineering Table Style)
//===========================================================================

namespace
{

std::string todayIsoDateString()
{
    const std::time_t now = std::time(nullptr);
    std::tm tmBuf {};
#ifdef _WIN32
    localtime_s(&tmBuf, &now);
#else
    localtime_r(&now, &tmBuf);
#endif
    char buf[32] {};
    if (std::strftime(buf, sizeof(buf), "%Y-%m-%d", &tmBuf) > 0) {
        return std::string(buf);
    }
    return "2026-01-01";
}

void applyEngineeringTableStyling(
    Spreadsheet::Sheet* sheet,
    int colCount,
    int rowCount,
    const std::vector<int>& colWidthsPx,
    const std::vector<int>& bodyColAlignments,
    int& outTotalPxW,
    int& outTotalPxH
)
{
    constexpr int kHeaderRowH = 27;
    constexpr int kDataRowH = 22;

    const Base::Color headerBg(0.90f, 0.92f, 0.95f, 1.0f);  // #e5eaf1
    const Base::Color headerFg(0.06f, 0.09f, 0.16f, 1.0f);  // #0f172a
    const Base::Color bodyFg(0.11f, 0.16f, 0.23f, 1.0f);    // #1c293b
    const Base::Color rowEvenBg(1.00f, 1.00f, 1.00f, 1.0f); // #ffffff
    const Base::Color rowOddBg(0.97f, 0.98f, 0.99f, 1.0f);  // #f8fafc
    const std::set<std::string> boldStyle {"bold"};

    outTotalPxW = 0;
    for (int c = 0; c < colCount; ++c) {
        const int w = (c < static_cast<int>(colWidthsPx.size())) ? colWidthsPx[static_cast<std::size_t>(c)] : 90;
        sheet->setColumnWidth(c, w);
        outTotalPxW += w;
    }

    sheet->setRowHeight(0, kHeaderRowH);
    for (int c = 0; c < colCount; ++c) {
        const App::CellAddress addr(0, c);
        sheet->setStyle(addr, boldStyle);
        sheet->setBackground(addr, headerBg);
        sheet->setForeground(addr, headerFg);
        sheet->setAlignment(
            addr,
            Spreadsheet::Cell::ALIGNMENT_HCENTER | Spreadsheet::Cell::ALIGNMENT_VCENTER
        );
    }

    outTotalPxH = kHeaderRowH;
    for (int r = 1; r < rowCount; ++r) {
        sheet->setRowHeight(r, kDataRowH);
        outTotalPxH += kDataRowH;
        const Base::Color& rowBg = (r % 2 == 0) ? rowOddBg : rowEvenBg;
        for (int c = 0; c < colCount; ++c) {
            const App::CellAddress addr(r, c);
            sheet->setBackground(addr, rowBg);
            sheet->setForeground(addr, bodyFg);
            const int hAlign = (c < static_cast<int>(bodyColAlignments.size()))
                ? bodyColAlignments[static_cast<std::size_t>(c)]
                : Spreadsheet::Cell::ALIGNMENT_LEFT;
            sheet->setAlignment(addr, hAlign | Spreadsheet::Cell::ALIGNMENT_VCENTER);
        }
    }
}

}  // namespace

std::vector<HoleTableRowEntry> DraftingTools::collectHoleTableEntries(
    const TechDraw::DrawViewPart* viewPart
)
{
    std::vector<HoleTableRowEntry> rows;
    if (!viewPart) {
        return rows;
    }

    const double scale = std::max(1e-6, viewPart->getScale());
    const double halfBoxXMm = (viewPart->getBoxX() / scale) * 0.5;
    const double halfBoxYMm = (viewPart->getBoxY() / scale) * 0.5;

    // Collect PartDesign::Hole features from view sources to enrich matching diameters with thread/cbore callouts.
    std::vector<HoleCalloutInfo> featureHoles;
    const Base::Type holeType = Base::Type::fromName("PartDesign::Hole");
    auto scanForHoles = [&](App::DocumentObject* root) {
        if (!root) {
            return;
        }
        std::vector<App::DocumentObject*> candidates = root->getOutListRecursive();
        candidates.push_back(root);
        for (App::DocumentObject* obj : candidates) {
            if (obj && !holeType.isBad() && obj->isDerivedFrom(holeType)) {
                HoleCalloutInfo info = extractHoleCalloutFromFeature(obj);
                if (info.diameterMm > 0.0) {
                    info.count = 1;
                    info.formattedCallout = formatHoleCalloutText(info);
                    featureHoles.push_back(std::move(info));
                }
            }
        }
    };
    for (App::DocumentObject* src : viewPart->getAllSources()) {
        scanForHoles(src);
    }

    // Scan projected visible circular edges (deduplicating concentric circles like counterbores/threads
    // by keeping the smallest inner bore diameter at each unique hole center).
    struct RawHole
    {
        double xMm {0.0};
        double yMm {0.0};
        double diamMm {0.0};
    };
    std::vector<RawHole> rawHoles;

    for (const auto& edge : viewPart->getEdgeGeometry()) {
        if (!edge || !edge->getHlrVisible() || edge->getGeomType() != TechDraw::GeomType::CIRCLE) {
            continue;
        }
        const auto circle = std::static_pointer_cast<TechDraw::Circle>(edge);
        const double diamMm = (circle->radius * 2.0) / scale;
        if (diamMm < 0.2) {
            continue;
        }
        // Projected geometry coordinates have +Y downward; invert Y so datum origin is bottom-left.
        const double xFromDatum = (circle->center.x / scale) + halfBoxXMm;
        const double yFromDatum = (-circle->center.y / scale) + halfBoxYMm;

        bool merged = false;
        for (auto& existing : rawHoles) {
            if (std::hypot(existing.xMm - xFromDatum, existing.yMm - yFromDatum) <= 0.25) {
                existing.diamMm = std::min(existing.diamMm, diamMm);
                merged = true;
                break;
            }
        }
        if (!merged) {
            rawHoles.push_back(RawHole {xFromDatum, yFromDatum, diamMm});
        }
    }

    if (rawHoles.empty()) {
        return rows;
    }

    // Sort cleanly left-to-right, then bottom-to-top
    std::sort(rawHoles.begin(), rawHoles.end(), [](const RawHole& a, const RawHole& b) {
        if (std::abs(a.xMm - b.xMm) > 0.5) {
            return a.xMm < b.xMm;
        }
        return a.yMm < b.yMm;
    });

    // Group by diameter (rounded to 0.05 mm) -> series A, B, C...
    std::map<long, char> seriesByDiam;
    std::map<char, int> countBySeries;
    char nextSeries = 'A';

    for (const auto& rh : rawHoles) {
        const long key = static_cast<long>(std::llround(rh.diamMm * 20.0));
        auto it = seriesByDiam.find(key);
        if (it == seriesByDiam.end()) {
            it = seriesByDiam.emplace(key, nextSeries).first;
            if (nextSeries < 'Z') {
                ++nextSeries;
            }
        }
        const char series = it->second;
        const int idx = ++countBySeries[series];

        HoleTableRowEntry entry;
        entry.tag = std::string(1, series) + std::to_string(idx);
        entry.xMm = rh.xMm;
        entry.yMm = rh.yMm;
        entry.diameterMm = rh.diamMm;

        // Enrich with PartDesign::Hole metadata if diameter matches within 0.2 mm
        std::string sizeSpec = "\xC3\x98" + formatCleanNumber(rh.diamMm, 2) + " THRU";
        for (const auto& fh : featureHoles) {
            if (std::abs(fh.diameterMm - rh.diamMm) <= 0.25 && !fh.formattedCallout.empty()) {
                sizeSpec = fh.formattedCallout;
                break;
            }
        }
        entry.sizeSpec = std::move(sizeSpec);
        rows.push_back(std::move(entry));
    }

    // Order final table by series letter then index (A1, A2, B1, ...)
    std::sort(rows.begin(), rows.end(), [](const HoleTableRowEntry& a, const HoleTableRowEntry& b) {
        if (a.tag.empty() || b.tag.empty()) {
            return a.tag < b.tag;
        }
        if (a.tag[0] != b.tag[0]) {
            return a.tag[0] < b.tag[0];
        }
        return std::atoi(a.tag.c_str() + 1) < std::atoi(b.tag.c_str() + 1);
    });

    return rows;
}

TechDraw::DrawViewSpreadsheet* DraftingTools::createOrUpdateHoleTableOnPage(
    TechDraw::DrawPage* page,
    TechDraw::DrawViewPart* viewPart
)
{
    if (!page || !page->getDocument()) {
        return nullptr;
    }

    if (!viewPart) {
        for (App::DocumentObject* v : page->Views.getValues()) {
            if (auto* dvp = dynamic_cast<TechDraw::DrawViewPart*>(v)) {
                viewPart = dvp;
                break;
            }
        }
    }
    if (!viewPart) {
        return nullptr;
    }

    App::Document* doc = page->getDocument();
    std::vector<HoleTableRowEntry> holes = collectHoleTableEntries(viewPart);

    // Reuse or create HoleTable_Spreadsheet
    Spreadsheet::Sheet* sheet = nullptr;
    for (App::DocumentObject* obj : doc->getObjectsOfType(Spreadsheet::Sheet::getClassTypeId())) {
        if (obj && std::string(obj->getNameInDocument()) == "HoleTable_Spreadsheet") {
            sheet = dynamic_cast<Spreadsheet::Sheet*>(obj);
            break;
        }
    }
    if (!sheet) {
        sheet = doc->addObject<Spreadsheet::Sheet>("HoleTable_Spreadsheet");
        if (!sheet) {
            return nullptr;
        }
        sheet->Label.setValue("Hole Table");
    }

    sheet->clearAll();
    sheet->setCell("A1", "TAG");
    sheet->setCell("B1", "X LOC");
    sheet->setCell("C1", "Y LOC");
    sheet->setCell("D1", "SIZE");

    int lastRow = 1;
    if (holes.empty()) {
        sheet->setCell("A2", "-");
        sheet->setCell("B2", "0.00");
        sheet->setCell("C2", "0.00");
        sheet->setCell("D2", "No circular holes detected");
        lastRow = 2;
    }
    else {
        for (std::size_t i = 0; i < holes.size(); ++i) {
            const int r = static_cast<int>(i) + 2;
            const auto& h = holes[i];
            sheet->setCell(("A" + std::to_string(r)).c_str(), h.tag.c_str());
            sheet->setCell(("B" + std::to_string(r)).c_str(), formatCleanNumber(h.xMm, 2).c_str());
            sheet->setCell(("C" + std::to_string(r)).c_str(), formatCleanNumber(h.yMm, 2).c_str());
            sheet->setCell(("D" + std::to_string(r)).c_str(), h.sizeSpec.c_str());
            lastRow = r;
        }
    }

    int totalPxW = 0;
    int totalPxH = 0;
    applyEngineeringTableStyling(
        sheet,
        4,
        lastRow,
        {56, 84, 84, 176},
        {
            Spreadsheet::Cell::ALIGNMENT_HCENTER,
            Spreadsheet::Cell::ALIGNMENT_RIGHT,
            Spreadsheet::Cell::ALIGNMENT_RIGHT,
            Spreadsheet::Cell::ALIGNMENT_LEFT,
        },
        totalPxW,
        totalPxH
    );
    sheet->recomputeFeature();

    TechDraw::DrawViewSpreadsheet* tableView = nullptr;
    for (App::DocumentObject* v : page->Views.getValues()) {
        if (auto* sv = dynamic_cast<TechDraw::DrawViewSpreadsheet*>(v)) {
            if (sv->Source.getValue() == sheet) {
                tableView = sv;
                break;
            }
        }
    }

    constexpr double kTableScale = 0.80;
    constexpr double kPxPerMm = 3.78;
    if (!tableView) {
        tableView = doc->addObject<TechDraw::DrawViewSpreadsheet>("HoleTable");
        if (!tableView) {
            return nullptr;
        }
        tableView->Label.setValue("Hole Table");
        tableView->Source.setValue(sheet);
        tableView->ScaleType.setValue("Custom");
        tableView->Scale.setValue(kTableScale);
        tableView->TextSize.setValue(13.0);
        tableView->LineWidth.setValue(0.55);
        tableView->TextColor.setValue(Base::Color(0.11f, 0.16f, 0.23f, 1.0f));

        double pageH = 297.0;
        if (page->Template.getValue()) {
            pageH = page->getPageHeight();
        }
        const double tableWidthMm = (static_cast<double>(totalPxW) * kTableScale) / kPxPerMm;
        const double tableHeightMm = (static_cast<double>(totalPxH) * kTableScale) / kPxPerMm;
        constexpr double kLeftBindingMarginMm = 26.0;
        constexpr double kTopBorderMarginMm = 16.0;
        // Anchor Hole Table cleanly to Top-Left corner inside ISO5457 binding & zone grid borders
        tableView->X.setValue(kLeftBindingMarginMm + tableWidthMm * 0.5);
        tableView->Y.setValue(std::max(tableHeightMm * 0.5 + kTopBorderMarginMm,
                                       pageH - kTopBorderMarginMm - tableHeightMm * 0.5));
        page->addView(tableView, false);
    }

    tableView->CellStart.setValue("A1");
    tableView->CellEnd.setValue("D" + std::to_string(std::max(2, lastRow)));
    tableView->recomputeFeature();
    return tableView;
}

TechDraw::DrawViewSpreadsheet* DraftingTools::createOrUpdateRevisionTableOnPage(
    TechDraw::DrawPage* page,
    const std::string& description,
    const std::string& approvedBy
)
{
    if (!page || !page->getDocument()) {
        return nullptr;
    }

    App::Document* doc = page->getDocument();
    Spreadsheet::Sheet* sheet = nullptr;
    for (App::DocumentObject* obj : doc->getObjectsOfType(Spreadsheet::Sheet::getClassTypeId())) {
        if (obj && std::string(obj->getNameInDocument()) == "RevisionTable_Spreadsheet") {
            sheet = dynamic_cast<Spreadsheet::Sheet*>(obj);
            break;
        }
    }

    int existingRows = 0;
    if (!sheet) {
        sheet = doc->addObject<Spreadsheet::Sheet>("RevisionTable_Spreadsheet");
        if (!sheet) {
            return nullptr;
        }
        sheet->Label.setValue("Revision Table");
        sheet->setCell("A1", "REV");
        sheet->setCell("B1", "DESCRIPTION");
        sheet->setCell("C1", "DATE");
        sheet->setCell("D1", "APPROVED");
        existingRows = 1;
    }
    else {
        // Count populated rows starting from row 1
        existingRows = 1;
        for (int r = 2; r <= 50; ++r) {
            std::string val;
            const std::string addr = "A" + std::to_string(r);
            if (auto* cell = sheet->getCell(App::CellAddress(addr))) {
                cell->getStringContent(val);
            }
            if (val.empty()) {
                break;
            }
            existingRows = r;
        }
    }

    const int nextRow = existingRows + 1;
    const int revIndex = nextRow - 2;  // 0 -> A, 1 -> B, ...
    const std::string revLetter = (revIndex < 26)
        ? std::string(1, static_cast<char>('A' + revIndex))
        : ("R" + std::to_string(revIndex + 1));
    const std::string desc = !description.empty()
        ? description
        : (revIndex == 0 ? "Initial Release" : "Drawing Updated");
    const std::string approver = !approvedBy.empty() ? approvedBy : "-";
    const std::string dateStr = todayIsoDateString();

    sheet->setCell(("A" + std::to_string(nextRow)).c_str(), revLetter.c_str());
    sheet->setCell(("B" + std::to_string(nextRow)).c_str(), desc.c_str());
    sheet->setCell(("C" + std::to_string(nextRow)).c_str(), dateStr.c_str());
    sheet->setCell(("D" + std::to_string(nextRow)).c_str(), approver.c_str());

    int totalPxW = 0;
    int totalPxH = 0;
    applyEngineeringTableStyling(
        sheet,
        4,
        nextRow,
        {50, 214, 92, 84},
        {
            Spreadsheet::Cell::ALIGNMENT_HCENTER,
            Spreadsheet::Cell::ALIGNMENT_LEFT,
            Spreadsheet::Cell::ALIGNMENT_HCENTER,
            Spreadsheet::Cell::ALIGNMENT_HCENTER,
        },
        totalPxW,
        totalPxH
    );
    sheet->recomputeFeature();

    TechDraw::DrawViewSpreadsheet* tableView = nullptr;
    TechDraw::DrawViewSpreadsheet* existingBomView = nullptr;
    for (App::DocumentObject* v : page->Views.getValues()) {
        if (auto* sv = dynamic_cast<TechDraw::DrawViewSpreadsheet*>(v)) {
            if (sv->Source.getValue() == sheet) {
                tableView = sv;
            }
            else if (sv->Source.getValue()
                     && std::string(sv->Source.getValue()->getNameInDocument()) == "BOM_Spreadsheet") {
                existingBomView = sv;
            }
        }
    }

    constexpr double kTableScale = 0.80;
    constexpr double kPxPerMm = 3.78;
    if (!tableView) {
        tableView = doc->addObject<TechDraw::DrawViewSpreadsheet>("RevisionTable");
        if (!tableView) {
            return nullptr;
        }
        tableView->Label.setValue("Revision Table");
        tableView->Source.setValue(sheet);
        tableView->ScaleType.setValue("Custom");
        tableView->Scale.setValue(kTableScale);
        tableView->TextSize.setValue(13.0);
        tableView->LineWidth.setValue(0.55);
        tableView->TextColor.setValue(Base::Color(0.11f, 0.16f, 0.23f, 1.0f));

        double pageW = 420.0;
        double pageH = 297.0;
        if (page->Template.getValue()) {
            pageW = page->getPageWidth();
            pageH = page->getPageHeight();
        }
        const double tableWidthMm = (static_cast<double>(totalPxW) * kTableScale) / kPxPerMm;
        const double tableHeightMm = (static_cast<double>(totalPxH) * kTableScale) / kPxPerMm;
        constexpr double kBorderMarginMm = 16.0;

        double anchorY = pageH - kBorderMarginMm - tableHeightMm * 0.5;
        // If a BOM table already occupies the top-right corner, stack Revision Table neatly below it.
        if (existingBomView) {
            anchorY = std::max(
                kBorderMarginMm + tableHeightMm * 0.5 + 45.0,
                existingBomView->Y.getValue() - 28.0 - tableHeightMm * 0.5
            );
        }
        tableView->X.setValue(std::max(tableWidthMm * 0.5 + kBorderMarginMm,
                                       pageW - kBorderMarginMm - tableWidthMm * 0.5));
        tableView->Y.setValue(std::max(tableHeightMm * 0.5 + kBorderMarginMm, anchorY));
        page->addView(tableView, false);
    }

    tableView->CellStart.setValue("A1");
    tableView->CellEnd.setValue("D" + std::to_string(std::max(2, nextRow)));
    tableView->recomputeFeature();
    return tableView;
}

//===========================================================================
// Stepped Offset Section View Helper
//===========================================================================

TechDraw::DrawComplexSection* DraftingTools::createSteppedSectionFrom2DPoints(
    TechDraw::DrawPage* page,
    TechDraw::DrawViewPart* baseView,
    const std::vector<Base::Vector3d>& cutPointsViewMm,
    const Base::Vector3d& cutNormal2DPage,
    const std::string& sectionSymbol,
    double placePageX,
    double placePageY
)
{
    if (!page || !baseView || !page->getDocument() || cutPointsViewMm.size() < 2) {
        return nullptr;
    }

    App::Document* doc = page->getDocument();
    const Base::Vector3d centroid = baseView->getOriginalCentroid();
    const gp_Ax2 cs = baseView->getProjectionCS(centroid);
    const gp_Dir xDir = cs.XDirection();
    const gp_Dir yDir = cs.YDirection();
    const Base::Vector3d bx(xDir.X(), xDir.Y(), xDir.Z());
    const Base::Vector3d by(yDir.X(), yDir.Y(), yDir.Z());

    BRepBuilderAPI_MakePolygon poly;
    int addedPts = 0;
    Base::Vector3d prev3d;
    for (const Base::Vector3d& pt2d : cutPointsViewMm) {
        const Base::Vector3d pt3d = centroid + bx * pt2d.x + by * pt2d.y;
        if (addedPts > 0 && (pt3d - prev3d).Length() < 1e-3) {
            continue;
        }
        poly.Add(gp_Pnt(pt3d.x, pt3d.y, pt3d.z));
        prev3d = pt3d;
        ++addedPts;
    }
    if (addedPts < 2 || !poly.IsDone()) {
        return nullptr;
    }

    auto* wireObj = doc->addObject<Part::Feature>("SectionProfile");
    if (!wireObj) {
        return nullptr;
    }
    wireObj->Label.setValue("Section " + sectionSymbol + " Profile");
    wireObj->Shape.setValue(poly.Wire());
    wireObj->recomputeFeature();

    auto* sec = doc->addObject<TechDraw::DrawComplexSection>("ComplexSection");
    if (!sec) {
        return nullptr;
    }

    sec->Label.setValue("Section " + sectionSymbol + "-" + sectionSymbol);
    sec->SectionSymbol.setValue(sectionSymbol);
    sec->Caption.setValue("SECTION " + sectionSymbol + "-" + sectionSymbol);
    sec->BaseView.setValue(baseView);
    sec->Source.setValues(baseView->Source.getValues());
    sec->XSource.setValues(baseView->XSource.getValues());
    sec->CuttingToolWireObject.setValue(wireObj);
    sec->ProjectionStrategy.setValue("Offset");
    sec->SectionOrigin.setValue(centroid);
    sec->setCSFromBase(cutNormal2DPage);
    sec->ScaleType.setValue(baseView->ScaleType.getValue());
    sec->Scale.setValue(baseView->Scale.getValue());
    sec->X.setValue(placePageX);
    sec->Y.setValue(placePageY);

    // Align perpendicular to the primary cut direction
    const bool horizontalMove = std::abs(cutNormal2DPage.x) >= std::abs(cutNormal2DPage.y);
    ProjectionMath::attachViewAlignment(
        sec,
        baseView,
        horizontalMove ? AlignmentKind::Horizontal : AlignmentKind::Vertical,
        cutNormal2DPage
    );

    page->addView(sec, false);
    sec->recomputeFeature();
    return sec;
}

DraftingTools::ProductionExportResult DraftingTools::exportProductionModelsAndBom(
    TechDraw::DrawPage* page,
    const std::string& outputDir,
    const std::string& baseName,
    bool exportStep,
    bool exportStl,
    bool exportBomCsv
)
{
    ProductionExportResult result;
    if (!page || !page->getDocument() || outputDir.empty()) {
        result.warnings.emplace_back("Invalid drawing page or output directory.");
        return result;
    }

    namespace fs = std::filesystem;
    std::error_code ec;
    fs::create_directories(fs::path(outputDir), ec);
    const std::string stem = baseName.empty() ? std::string(page->Label.getValue()) : baseName;
    App::Document* doc = page->getDocument();

    // Gather unique 3D source shapes referenced by views on this page
    if (exportStep || exportStl) {
        std::set<const App::DocumentObject*> seenSources;
        TopoDS_Compound compound;
        BRep_Builder builder;
        builder.MakeCompound(compound);
        int shapeCount = 0;

        auto appendObjShape = [&](App::DocumentObject* obj) {
            if (!obj || !seenSources.insert(obj).second) {
                return;
            }
            const TopoDS_Shape sh = Part::Feature::getShape(
                obj,
                Part::ShapeOption::NeedSubElement | Part::ShapeOption::ResolveLink
                    | Part::ShapeOption::Transform
            );
            if (!sh.IsNull()) {
                builder.Add(compound, sh);
                ++shapeCount;
            }
        };

        for (App::DocumentObject* viewObj : page->Views.getValues()) {
            if (auto* dvp = dynamic_cast<TechDraw::DrawViewPart*>(viewObj)) {
                for (App::DocumentObject* src : dvp->getAllSources()) {
                    appendObjShape(src);
                }
            }
        }
        if (shapeCount == 0) {
            for (App::DocumentObject* obj : doc->getObjectsOfType(Part::Feature::getClassTypeId())) {
                appendObjShape(obj);
            }
        }

        if (shapeCount > 0) {
            Part::TopoShape topo(compound);
            if (exportStep) {
                const std::string stepPath = (fs::path(outputDir) / (stem + ".step")).string();
                try {
                    topo.exportStep(stepPath.c_str());
                    result.writtenFiles.push_back(stepPath);
                }
                catch (const std::exception& e) {
                    result.warnings.push_back(std::string("STEP export failed: ") + e.what());
                }
            }
            if (exportStl) {
                const std::string stlPath = (fs::path(outputDir) / (stem + ".stl")).string();
                try {
                    topo.exportStl(stlPath.c_str(), 0.1);
                    result.writtenFiles.push_back(stlPath);
                }
                catch (const std::exception& e) {
                    result.warnings.push_back(std::string("STL export failed: ") + e.what());
                }
            }
        }
        else {
            result.warnings.emplace_back("No 3D solid sources found for STEP/STL export.");
        }
    }

    if (exportBomCsv) {
        const std::string csvPath = (fs::path(outputDir) / (stem + "_BOM.csv")).string();
        const auto rows = collectBomEntries(doc);
        auto csvEscape = [](const std::string& val) {
            if (val.find_first_of(",\"\n\r") == std::string::npos) {
                return val;
            }
            std::string out = "\"";
            for (char ch : val) {
                if (ch == '"') {
                    out += "\"\"";
                }
                else {
                    out.push_back(ch);
                }
            }
            out.push_back('"');
            return out;
        };

        std::ofstream ofs(csvPath, std::ios::out | std::ios::trunc);
        if (ofs.is_open()) {
            ofs << "Item,Part Number,Quantity,Material,Description\n";
            for (const auto& r : rows) {
                ofs << csvEscape(r.itemNumber) << "," << csvEscape(r.partNumber) << ","
                    << r.quantity << "," << csvEscape(r.material) << ","
                    << csvEscape(r.description) << "\n";
            }
            ofs.close();
            result.writtenFiles.push_back(csvPath);
        }
        else {
            result.warnings.push_back("Could not open BOM CSV for writing: " + csvPath);
        }
    }

    return result;
}

}  // namespace Drawing
