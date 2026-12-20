// Headless host for a Visual Pinball table script.
//
// Runs the table's VBScript in the same engine VPX Standalone uses, against stub
// table objects and a virtual clock. There is no physics: the driver (bm.py)
// decides where balls go and fires the matching _Hit events.
//
// Line protocol: one command per stdin line, one JSON object per stdout line.
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <functional>
#include <iostream>
#include <map>
#include <memory>
#include <set>
#include <sstream>
#include <string>
#include <unordered_map>
#include <vector>

#include <signal.h>
#include <unistd.h>

#define INITGUID
#include "libwinevbs.h"
#include <oleauto.h>
#undef min
#undef max

DEFINE_GUID(CLSID_VBScript_, 0xb54f3741, 0x5b07, 0x11cf, 0xa4, 0xb0, 0x0, 0xaa, 0x0, 0x4a, 0x55, 0xe8);

using std::string;
using std::wstring;

static string lower(string s) { for (auto& c : s) c = (char)tolower((unsigned char)c); return s; }
static string narrow(const WCHAR* w) { string s; if (w) for (; *w; ++w) s += (*w < 256) ? (char)*w : '?'; return s; }
static wstring widen(const string& s) { wstring w; for (unsigned char c : s) w += (wchar_t)c; return w; }

static string jstr(const string& s)
{
   string o = "\"";
   for (unsigned char c : s) {
      if (c == '"' || c == '\\') { o += '\\'; o += (char)c; }
      else if (c < 32 || c > 126) { char b[8]; snprintf(b, sizeof b, "\\u%04x", c); o += b; }
      else o += (char)c;
   }
   return o + "\"";
}

// ---- names <-> DISPIDs ---------------------------------------------------
static std::map<string, double> g_options; // in-game menu values by lower case name
static std::unordered_map<string, DISPID> g_ids;
static std::vector<string> g_names(1);
static DISPID intern(const string& n)
{
   auto k = lower(n);
   auto it = g_ids.find(k);
   if (it != g_ids.end()) return it->second;
   g_names.push_back(k);
   return g_ids[k] = (DISPID)g_names.size() - 1;
}

// ---- VARIANT wrapper -----------------------------------------------------
struct Var {
   VARIANT v;
   Var() { VariantInit(&v); }
   Var(int i) { VariantInit(&v); V_VT(&v) = VT_I4; V_I4(&v) = i; }
   Var(double d) { VariantInit(&v); V_VT(&v) = VT_R8; V_R8(&v) = d; }
   Var(bool b) { VariantInit(&v); V_VT(&v) = VT_BOOL; V_BOOL(&v) = b ? VARIANT_TRUE : VARIANT_FALSE; }
   Var(const string& s) { VariantInit(&v); V_VT(&v) = VT_BSTR; V_BSTR(&v) = SysAllocString(widen(s).c_str()); }
   Var(const char* s) : Var(string(s)) {}
   Var(IDispatch* d) { VariantInit(&v); V_VT(&v) = VT_DISPATCH; V_DISPATCH(&v) = d; if (d) d->AddRef(); }
   Var(const Var& o) { VariantInit(&v); VariantCopyInd(&v, (VARIANT*)&o.v); }
   explicit Var(const VARIANT* p) { VariantInit(&v); VariantCopyInd(&v, (VARIANT*)p); }
   Var& operator=(const Var& o) { if (this != &o) { VariantClear(&v); VariantCopyInd(&v, (VARIANT*)&o.v); } return *this; }
   ~Var() { VariantClear(&v); }
   double num() const
   {
      VARIANT t; VariantInit(&t);
      double d = 0;
      if (SUCCEEDED(VariantChangeType(&t, (VARIANT*)&v, 0, VT_R8))) d = V_R8(&t);
      VariantClear(&t);
      return d;
   }
   bool truth() const { return num() != 0; }
   string str() const
   {
      if (V_VT(&v) == VT_DISPATCH) return "[object]";
      VARIANT t; VariantInit(&t);
      string s;
      if (SUCCEEDED(VariantChangeType(&t, (VARIANT*)&v, 0, VT_BSTR))) s = narrow(V_BSTR(&t));
      VariantClear(&t);
      return s;
   }
   IDispatch* disp() const { return V_VT(&v) == VT_DISPATCH ? V_DISPATCH(&v) : nullptr; }
};

static string json(const Var& x);
static void copyTo(VARIANT* out, const Var& x) { if (out) VariantCopy(out, (VARIANT*)&x.v); }
static const GUID NOGUID = {};

// ---- world ---------------------------------------------------------------
static double g_now = 0; // ms
static bool g_stop = false; // driver wants control back (a ball moved)
static std::vector<string> g_log, g_errors;
static int g_lockDepth = 0, g_lockMax = 0;
static string g_context = "load";
static void logev(const string& kind, const string& rest) { g_log.push_back("{\"t\":" + std::to_string((long)g_now) + ",\"k\":" + jstr(kind) + rest + "}"); }
static string kv(const char* k, const string& v) { return string(",\"") + k + "\":" + jstr(v); }
static string kv(const char* k, double v) { std::ostringstream o; o << ",\"" << k << "\":" << v; return o.str(); }

// Just enough ITypeInfo for TypeName(obj).
struct TypeInfo : ITypeInfo {
   string name;
   explicit TypeInfo(string n) : name(std::move(n)) {}
   virtual ~TypeInfo() {}
   HRESULT WINAPI QueryInterface(REFIID, void** p) override { *p = this; return S_OK; }
   ULONG WINAPI AddRef() override { return 2; }
   ULONG WINAPI Release() override { return 1; }
   HRESULT WINAPI GetTypeAttr(TYPEATTR**) override { return E_NOTIMPL; }
   HRESULT WINAPI GetTypeComp(ITypeComp**) override { return E_NOTIMPL; }
   HRESULT WINAPI GetFuncDesc(UINT, FUNCDESC**) override { return E_NOTIMPL; }
   HRESULT WINAPI GetVarDesc(UINT, VARDESC**) override { return E_NOTIMPL; }
   HRESULT WINAPI GetNames(MEMBERID, BSTR*, UINT, UINT*) override { return E_NOTIMPL; }
   HRESULT WINAPI GetRefTypeOfImplType(UINT, HREFTYPE*) override { return E_NOTIMPL; }
   HRESULT WINAPI GetImplTypeFlags(UINT, INT*) override { return E_NOTIMPL; }
   HRESULT WINAPI GetIDsOfNames(LPOLESTR*, UINT, MEMBERID*) override { return E_NOTIMPL; }
   HRESULT WINAPI Invoke(PVOID, MEMBERID, WORD, DISPPARAMS*, VARIANT*, EXCEPINFO*, UINT*) override { return E_NOTIMPL; }
   HRESULT WINAPI GetDocumentation(MEMBERID, BSTR* n, BSTR*, DWORD*, BSTR*) override { if (n) *n = SysAllocString(widen(name).c_str()); return S_OK; }
   HRESULT WINAPI GetDllEntry(MEMBERID, INVOKEKIND, BSTR*, BSTR*, WORD*) override { return E_NOTIMPL; }
   HRESULT WINAPI GetRefTypeInfo(HREFTYPE, ITypeInfo**) override { return E_NOTIMPL; }
   HRESULT WINAPI AddressOfMember(MEMBERID, INVOKEKIND, PVOID*) override { return E_NOTIMPL; }
   HRESULT WINAPI CreateInstance(IUnknown*, REFIID, PVOID*) override { return E_NOTIMPL; }
   HRESULT WINAPI GetMops(MEMBERID, BSTR*) override { return E_NOTIMPL; }
   HRESULT WINAPI GetContainingTypeLib(ITypeLib**, UINT*) override { return E_NOTIMPL; }
   void WINAPI ReleaseTypeAttr(TYPEATTR*) override {}
   void WINAPI ReleaseFuncDesc(FUNCDESC*) override {}
   void WINAPI ReleaseVarDesc(VARDESC*) override {}
};
static ITypeInfo* typeInfoFor(const string& t)
{
   static std::map<string, TypeInfo*> m;
   auto& i = m[t];
   if (!i) i = new TypeInfo(t);
   return i;
}

struct Obj;
static std::unordered_map<string, Obj*> g_objs;
static std::vector<Obj*> g_balls;
static std::vector<Obj*> g_timers;
static Obj* g_active = nullptr;
static std::map<Obj*, std::pair<const char*, double>> g_moving; // flippers on the move: target angle property, arrival
static int g_ballSeq = 0;
static std::map<string, string> g_saved; // LoadValue/SaveValue
static std::map<string, long> g_sounds;
static std::set<string> g_unknownProps;
static bool callScript(const string& name, const std::vector<Var>& args, bool* found = nullptr);
static int g_version = 1073;
static bool g_pup = false; // PinUP Player installed?
static string g_pupPacks;   // folder with the PuP packs, ends with /
static bool g_pupLate = false; // like VPX: GetRoot is empty until a pack is loaded
static string g_coreDir;

static const std::set<string> BOOLS = { "enabled", "visible", "timerenabled", "isdropped", "collidable", "sidevisible",
   "disabled", "hashitevent", "addblend", "playing" };

struct Obj : IDispatch {
   string name, type;
   std::unordered_map<DISPID, Var> props;
   std::vector<Obj*> items; // Collection
   std::unordered_map<string, Obj*> kids;
   ULONG refs = 1;
   bool dead = false;
   double next = 0; // timer due

   Obj(string n, string t) : name(std::move(n)), type(std::move(t)) {}
   virtual ~Obj() {}

   HRESULT WINAPI QueryInterface(REFIID riid, void** ppv) override
   {
      if (IsEqualGUID(riid, IID_IUnknown) || IsEqualGUID(riid, IID_IDispatch)) { *ppv = this; AddRef(); return S_OK; }
      *ppv = nullptr;
      return E_NOINTERFACE;
   }
   ULONG WINAPI AddRef() override { return ++refs; }
   ULONG WINAPI Release() override { return refs > 1 ? --refs : 1; } // objects live for the whole run
   HRESULT WINAPI GetTypeInfoCount(UINT* p) override { *p = 1; return S_OK; }
   HRESULT WINAPI GetTypeInfo(UINT, LCID, ITypeInfo** t) override { *t = typeInfoFor(type == "Ball" ? "IBall" : type); return S_OK; }
   HRESULT WINAPI GetIDsOfNames(REFIID, LPOLESTR* n, UINT c, LCID, DISPID* ids) override
   {
      for (UINT i = 0; i < c; i++) ids[i] = intern(narrow(n[i]));
      return S_OK;
   }

   bool has(const char* n) { return props.count(intern(n)) > 0; }
   Var get(const char* n) { auto it = props.find(intern(n)); return it == props.end() ? Var(0) : it->second; }
   void set(const char* n, const Var& v) { props[intern(n)] = v; }
   Obj* kid(const string& n, const string& t)
   {
      auto& k = kids[lower(n)];
      if (!k) { k = new Obj(n, t); k->set("name", Var(n)); }
      return k;
   }

   const char* enabledKey() const { return type == "Timer" ? "enabled" : "timerenabled"; }
   const char* intervalKey() const { return type == "Timer" ? "interval" : "timerinterval"; }
   double interval()
   {
      double i = has(intervalKey()) ? get(intervalKey()).num() : 100;
      return i <= 0 ? 16 : i; // -1/-2: once per frame
   }
   void track()
   {
      if (std::find(g_timers.begin(), g_timers.end(), this) == g_timers.end()) g_timers.push_back(this);
   }

   Var read(const string& p, DISPID id)
   {
      auto it = props.find(id);
      if (it != props.end()) return it->second;
      if (type == "Media") {
         if (p == "controls" || p == "settings" || p == "currentmedia") return Var((IDispatch*)kid(p, "Media"));
         if (p == "playstate") return Var(0);
      }
      if (p == "uservalue") return Var();
      if (p == "name") return Var(name);
      if (BOOLS.count(p)) return Var(false);
      if (p == "interval" || p == "timerinterval") return Var(100);
      if (p == "image" || p == "material" || p == "text") return Var("");
      if (p == "x" || p == "y" || p == "z") return Var(0.0);
      g_unknownProps.insert(type + "." + p);
      return Var(0);
   }

   void write(const string& p, DISPID id, Var v)
   {
      if (BOOLS.count(p)) v = Var(v.truth());
      else if (p == "state" && type == "Light") v = Var((int)lround(fabs(v.num())));
      else if (p == "interval" || p == "timerinterval") v = Var((int)lround(v.num()));
      else if (type == "Label" && p == "text") v = Var(v.str());
      bool was = false;
      if (p == enabledKey()) was = has(enabledKey()) && get(enabledKey()).truth();
      props[id] = v;
      if (p == enabledKey() && type != "Trough") {
         if (v.truth() && !was) { next = g_now + interval(); track(); }
      }
      else if (p == intervalKey()) next = g_now + interval();
      if (type == "Ball" && p == "vely" && v.num() < -10) {
         logev("ballvel", kv("ball", get("id").num()) + kv("vely", v.num()));
         g_stop = true;
      }
      if (type == "Ball" && p == "y" && v.num() > 2100) { // the script moves it to the drain
         logev("todrain", kv("ball", get("id").num()));
         g_stop = true;
      }
   }

   Obj* ballHere()
   {
      for (auto* b : g_balls) if (b->get("at").str() == lower(name)) return b;
      return nullptr;
   }
   Var makeBall(double radius)
   {
      auto* b = new Obj("ball", "Ball");
      b->set("id", Var(++g_ballSeq));
      b->set("at", Var(lower(name)));
      b->set("x", get("x")); b->set("y", get("y")); b->set("z", Var(25.0));
      for (auto n : { "velx", "vely", "velz" }) b->set(n, Var(0.0));
      b->set("radius", Var(radius)); b->set("mass", Var(1.0)); b->set("color", Var(0));
      g_balls.push_back(b);
      g_active = b;
      logev("create", kv("obj", name) + kv("ball", g_ballSeq));
      g_stop = true;
      return Var((IDispatch*)b);
   }
   void kill()
   {
      if (Obj* b = ballHere()) {
         logev("destroy", kv("obj", name) + kv("ball", b->get("id").num()));
         b->dead = true;
         g_balls.erase(std::find(g_balls.begin(), g_balls.end(), b));
         g_stop = true;
      }
   }

   // Returns false when `m` is not a method of this object.
   bool method(const string& m, std::vector<Var>& a, Var& r)
   {
      if (type == "Table" && m == "option") { // name, min, max, step, default, unit [, names]; checked like VPX does
         if (a.size() < 6) return false;
         double lo = a[1].num(), hi = a[2].num(), step = a[3].num(), def = a[4].num();
         bool ok = lo < hi && step > 0 && def >= lo && def <= hi;
         if (a.size() > 6) {
            LONG l = 0, u = -1;
            SAFEARRAY* sa = V_VT(&a[6].v) == (VT_ARRAY | VT_VARIANT) ? V_ARRAY(&a[6].v) : nullptr;
            if (sa) { SafeArrayGetLBound(sa, 1, &l); SafeArrayGetUBound(sa, 1, &u); }
            ok = ok && sa && step == 1 && u - l == hi - lo;
         }
         if (!ok) logev("bad-option", kv("name", a[0].str()));
         auto it = g_options.find(lower(a[0].str()));
         double v = it == g_options.end() ? def : it->second;
         r = Var(std::min(hi, std::max(lo, lo + step * std::round((v - lo) / step))));
         return true;
      }
      if (type == "Ball" && m == "destroyball") { // like VPX: takes the active ball, not this one
         auto it = std::find(g_balls.begin(), g_balls.end(), g_active);
         if (it != g_balls.end()) {
            logev("destroy", kv("obj", (*it)->get("at").str()) + kv("ball", (*it)->get("id").num()));
            (*it)->dead = true; g_balls.erase(it); g_stop = true;
         }
         g_active = g_balls.empty() ? nullptr : g_balls.front();
         return true;
      }
      if (type == "Kicker") {
         if (m == "createball") { r = makeBall(25); return true; }
         if (m == "createsizedball" || m == "createsizedballwithmass") { r = makeBall(a.empty() ? 25 : a[0].num()); return true; }
         if (m == "destroyball") { kill(); return true; }
         if (m == "ballcntover") { r = Var(ballHere() ? 1 : 0); return true; }
         if (m == "kick" || m == "kickz" || m == "kickxyz") {
            Obj* b = ballHere();
            logev("kick", kv("obj", name) + kv("ball", b ? b->get("id").num() : 0));
            if (b) { b->set("at", Var("moving")); g_stop = true; }
            return true;
         }
      }
      if (type == "Light" && (m == "getinplaystatebool" || m == "getinplaystate" || m == "getinplayintensity")) {
         int st = (int)get("state").num();
         double iv = has("blinkinterval") ? get("blinkinterval").num() : 125;
         r = Var(st == 1 || (st == 2 && ((long)(g_now / (iv > 0 ? iv : 125)) & 1)));
         return true;
      }
      if (type == "Flipper") {
         if (m == "rotatetoend") { g_moving[this] = { "endangle", g_now + 20 }; return true; } // takes time, like a real flipper
         if (m == "rotatetostart") { g_moving[this] = { "startangle", g_now + 20 }; return true; }
      }
      if (type == "Plunger") {
         if (m == "fire" || m == "autofire") { logev("plunge", kv("obj", name)); g_stop = true; return true; }
         if (m == "pullback") return true;
         if (m == "position") { r = Var(0.0); return true; }
      }
      if (type == "LightSeq" && (m == "play" || m == "stopplay")) { set("playing", Var(m == "play")); return true; }
      if (type == "Media" && (m == "play" || m == "pause" || m == "stop")) {
         set("playstate", Var(m == "play" ? 3 : m == "pause" ? 2 : 1));
         return true;
      }
      if (type == "PuP" && m == "b2sinit") {
         logev("pup", kv("pack", a[1].str()));
         if (g_pupLate) set("getroot", Var(std::ifstream(g_pupPacks + a[1].str() + "/screens.pup") ? g_pupPacks : string()));
         return true;
      }
      if (type == "B2S" && m == "b2ssetdata") { logev("dof", kv("id", a[0].num()) + kv("state", a[1].num())); return true; }
      if (type == "FlexDMD" || type == "Group") {
         if (m == "lockrenderthread") { g_lockDepth++; g_lockMax = std::max(g_lockMax, g_lockDepth); return true; }
         if (m == "unlockrenderthread") { g_lockDepth--; return true; }
         if (m == "newgroup") { r = Var((IDispatch*)actor(a[0].str(), "Group")); return true; }
         if (m == "newlabel") {
            Obj* o = actor(a[0].str(), "Label");
            if (a.size() > 1) o->set("font", a[1]);
            if (a.size() > 2) o->set("text", Var(a[2].str()));
            o->set("visible", Var(true));
            r = Var((IDispatch*)o);
            return true;
         }
         if (m == "newimage" || m == "newvideo" || m == "newframe") {
            Obj* o = actor(a[0].str(), m == "newimage" ? "Image" : "Video");
            if (a.size() > 1) o->set("file", Var(a[1].str()));
            o->set("visible", Var(true));
            r = Var((IDispatch*)o);
            return true;
         }
         if (m == "newfont") { auto* f = new Obj(a[0].str(), "Font"); r = Var((IDispatch*)f); return true; }
         if (m == "getlabel" || m == "getimage" || m == "getvideo" || m == "getframe" || m == "getgroup") {
            auto it = g_objs.find("$dmd." + lower(a[0].str()));
            if (it == g_objs.end()) { logev("dmd-missing", kv("name", a[0].str())); r = Var((IDispatch*)nullptr); }
            else r = Var((IDispatch*)it->second);
            return true;
         }
         if (m == "stage") { r = Var((IDispatch*)actor("stage", "Group")); return true; }
         if (m == "addactor" || m == "removeall" || m == "remove" || m == "removeactor") return true;
      }
      if (type == "Label" || type == "Image" || type == "Video")
         if (m == "setalignedposition" || m == "setbounds" || m == "setposition" || m == "setsize" || m == "seek") return true;
      return false;
   }
   Obj* actor(const string& n, const string& t)
   {
      auto& o = g_objs["$dmd." + lower(n)];
      if (!o) o = new Obj(n, t);
      return o;
   }

   HRESULT WINAPI Invoke(DISPID id, REFIID, LCID, WORD flags, DISPPARAMS* dp, VARIANT* res, EXCEPINFO* ei, UINT*) override
   {
      if (res) VariantInit(res);
      auto fail = [&](const string& why) {
         if (ei) { memset(ei, 0, sizeof *ei); ei->bstrDescription = SysAllocString(widen(why).c_str()); ei->scode = E_FAIL; }
         return DISP_E_EXCEPTION;
      };
      if (dead) return fail("destroyed ball accessed");
      std::vector<Var> a;
      for (int i = (int)dp->cArgs - 1; i >= 0; --i) a.emplace_back(&dp->rgvarg[i]);
      string p = id > 0 && id < (DISPID)g_names.size() ? g_names[id] : "";
      if (flags & (DISPATCH_PROPERTYPUT | DISPATCH_PROPERTYPUTREF)) {
         if (a.empty()) return DISP_E_BADPARAMCOUNT;
         if (a.size() > 1) return S_OK; // indexed put, e.g. Controller.Switch(n)
         if (id == DISPID_VALUE) return S_OK;
         write(p, id, a.back());
         return S_OK;
      }
      if (type == "Collection") {
         if (id == DISPID_NEWENUM) return enumerate(res);
         if (p == "count") { copyTo(res, Var((int)items.size())); return S_OK; }
         if (id == DISPID_VALUE || p == "item") {
            if (a.empty()) return DISP_E_BADPARAMCOUNT;
            int i = (int)a[0].num();
            if (i < 0 || i >= (int)items.size()) return DISP_E_BADINDEX;
            copyTo(res, Var((IDispatch*)items[i]));
            return S_OK;
         }
      }
      Var r;
      if (id == DISPID_VALUE) r = Var(name);
      else if (method(p, a, r)) {}
      else if (a.empty()) r = read(p, id);
      else { g_unknownProps.insert(type + "." + p + "()"); r = Var(0); }
      if (res) VariantCopy(res, &r.v);
      return S_OK;
   }
   HRESULT enumerate(VARIANT* res);
};

struct Enum : IEnumVARIANT {
   std::vector<Obj*> items; size_t i = 0; ULONG refs = 1;
   HRESULT WINAPI QueryInterface(REFIID riid, void** ppv) override
   {
      if (IsEqualGUID(riid, IID_IUnknown) || IsEqualGUID(riid, IID_IEnumVARIANT)) { *ppv = this; AddRef(); return S_OK; }
      *ppv = nullptr; return E_NOINTERFACE;
   }
   ULONG WINAPI AddRef() override { return ++refs; }
   ULONG WINAPI Release() override { ULONG r = --refs; if (!r) delete this; return r; }
   HRESULT WINAPI Next(ULONG n, VARIANT* out, ULONG* got) override
   {
      ULONG c = 0;
      for (; c < n && i < items.size(); ++c, ++i) { VariantInit(&out[c]); copyTo(&out[c], Var((IDispatch*)items[i])); }
      if (got) *got = c;
      return c == n ? S_OK : S_FALSE;
   }
   HRESULT WINAPI Skip(ULONG n) override { i += n; return S_OK; }
   HRESULT WINAPI Reset() override { i = 0; return S_OK; }
   HRESULT WINAPI Clone(IEnumVARIANT** o) override { auto* e = new Enum; e->items = items; e->i = i; *o = e; return S_OK; }
   virtual ~Enum() {}
};
HRESULT Obj::enumerate(VARIANT* res)
{
   auto* e = new Enum; e->items = items;
   V_VT(res) = VT_UNKNOWN; V_UNKNOWN(res) = e;
   return S_OK;
}

static string json(const Var& x)
{
   switch (V_VT(&x.v)) {
   case VT_EMPTY: case VT_NULL: return "null";
   case VT_BOOL: return V_BOOL(&x.v) ? "true" : "false";
   case VT_BSTR: return jstr(x.str());
   case VT_DISPATCH: return x.disp() ? "\"[object]\"" : "null";
   default: {
      char b[64]; double d = x.num();
      if (d == std::floor(d) && fabs(d) < 1e15) snprintf(b, sizeof b, "%.0f", d); else snprintf(b, sizeof b, "%.10g", d);
      return b;
   }
   }
}

// ---- global namespace (what VPX exposes to scripts) ----------------------
static const std::map<string, int> CONSTS = {
   { "leftflipperkey", 42 }, { "rightflipperkey", 54 }, { "stagedleftflipperkey", 30 }, { "startgamekey", 2 },
   { "addcreditkey", 6 }, { "addcreditkey2", 5 }, { "plungerkey", 28 }, { "lefttiltkey", 44 }, { "righttiltkey", 53 },
   { "centertiltkey", 57 }, { "mechanicaltilt", 20 }, { "leftmagnasave", 29 }, { "rightmagnasave", 157 }, { "lockbarkey", 56 },
   { "exitgame", 16 }, { "lightstateoff", 0 }, { "lightstateon", 1 }, { "lightstateblinking", 2 }
};

struct Global : Obj {
   Global() : Obj("Global", "Global") {}
   HRESULT WINAPI GetIDsOfNames(REFIID, LPOLESTR* n, UINT c, LCID, DISPID* ids) override
   {
      string k = lower(narrow(n[0]));
      if (c != 1 || !known(k)) return DISP_E_UNKNOWNNAME;
      ids[0] = intern(k);
      return S_OK;
   }
   static bool known(const string& k)
   {
      static const std::set<string> F = { "playsound", "stopsound", "getballs", "getelements", "gettextfile", "loadvalue", "savevalue", "nudge",
         "updatematerial", "updatematerialphysics", "getmaterial", "materialcolor", "activeball", "gametime", "systemtime",
         "userdirectory", "tablesdirectory", "scriptsdirectory", "musicdirectory", "nightday", "version", "versionmajor",
         "versionminor", "versionrevision", "vpbuildversion", "debug", "playmusic", "endmusic", "renderingmode",
         "disablestaticprerendering", "dmdwidth", "dmdheight", "dmdpixels", "dmdcoloredpixels", "beginmodal", "endmodal", "quitplayer", "sim_error" };
      return F.count(k) || CONSTS.count(k) || (k.rfind("seq", 0) == 0 && k.size() > 5 && k != "sequence") || (g_objs.count(k) && k[0] != '$');
   }
   HRESULT WINAPI Invoke(DISPID id, REFIID, LCID, WORD flags, DISPPARAMS* dp, VARIANT* res, EXCEPINFO*, UINT*) override
   {
      if (res) VariantInit(res);
      std::vector<Var> a;
      for (int i = (int)dp->cArgs - 1; i >= 0; --i) a.emplace_back(&dp->rgvarg[i]);
      const string& p = g_names[id];
      if (flags & (DISPATCH_PROPERTYPUT | DISPATCH_PROPERTYPUTREF)) return S_OK;
      Var r;
      auto o = g_objs.find(p);
      if (o != g_objs.end()) {
         if (!a.empty()) { // collection(index)
            return o->second->Invoke(DISPID_VALUE, NOGUID, 0, flags, dp, res, nullptr, nullptr);
         }
         r = Var((IDispatch*)o->second);
      }
      else if (CONSTS.count(p)) r = Var(CONSTS.at(p));
      else if (p == "gametime" || p == "systemtime") r = Var((int)g_now);
      else if (p == "activeball") r = Var((IDispatch*)g_active);
      else if (p == "playsound") { if (!a.empty()) { string s = a[0].str(); g_sounds[s]++; if (!s.empty()) logev("sound", kv("name", s)); } }
      else if (p == "getballs") {
         SAFEARRAYBOUND b; b.lLbound = 0; b.cElements = (ULONG)g_balls.size();
         SAFEARRAY* sa = SafeArrayCreate(VT_VARIANT, 1, &b);
         VARIANT* d; SafeArrayAccessData(sa, (void**)&d);
         for (size_t i = 0; i < g_balls.size(); ++i) copyTo(&d[i], Var((IDispatch*)g_balls[i]));
         SafeArrayUnaccessData(sa);
         if (res) { V_VT(res) = VT_ARRAY | VT_VARIANT; V_ARRAY(res) = sa; } else SafeArrayDestroy(sa);
         return S_OK;
      }
      else if (p == "getelements") { // the objects of the table, like VPX
         std::vector<Obj*> e;
         for (auto& k : std::map<string, Obj*>(g_objs.begin(), g_objs.end()))
            if (k.first[0] != '$' && k.second->type != "Collection" && k.second->type != "Table" && k.second->type != "Debug") e.push_back(k.second);
         SAFEARRAYBOUND b; b.lLbound = 0; b.cElements = (ULONG)e.size();
         SAFEARRAY* sa = SafeArrayCreate(VT_VARIANT, 1, &b);
         VARIANT* d; SafeArrayAccessData(sa, (void**)&d);
         for (size_t i = 0; i < e.size(); ++i) copyTo(&d[i], Var((IDispatch*)e[i]));
         SafeArrayUnaccessData(sa);
         if (res) { V_VT(res) = VT_ARRAY | VT_VARIANT; V_ARRAY(res) = sa; } else SafeArrayDestroy(sa);
         return S_OK;
      }
      else if (p == "gettextfile") {
         std::ifstream f(g_coreDir + "/" + lower(a[0].str()));
         if (!f) return E_FAIL;
         std::stringstream ss; ss << f.rdbuf();
         r = Var(ss.str());
      }
      else if (p == "loadvalue") { auto it = g_saved.find(a[1].str()); r = Var(it == g_saved.end() ? string() : it->second); }
      else if (p == "savevalue") { g_saved[a[1].str()] = a[2].str(); }
      else if (p == "userdirectory" || p == "tablesdirectory" || p == "scriptsdirectory" || p == "musicdirectory") r = Var("C:\\vp\\User\\");
      else if (p == "nightday") r = Var(50);
      else if (p == "versionmajor") r = Var(g_version / 100);
      else if (p == "versionminor") r = Var(g_version / 10 % 10);
      else if (p == "versionrevision") r = Var(g_version % 10);
      else if (p == "version" || p == "vpbuildversion") r = Var(g_version * 10);
      else if (p.rfind("seq", 0) == 0) r = Var(1);
      if (res) VariantCopy(res, &r.v);
      return S_OK;
   }
};
static Global g_global;

// ---- script site ---------------------------------------------------------
struct Site : IActiveScriptSite {
   HRESULT WINAPI QueryInterface(REFIID riid, void** ppv) override
   {
      if (IsEqualGUID(riid, IID_IUnknown) || IsEqualGUID(riid, IID_IActiveScriptSite)) { *ppv = this; return S_OK; }
      *ppv = nullptr; return E_NOINTERFACE;
   }
   ULONG WINAPI AddRef() override { return 2; }
   ULONG WINAPI Release() override { return 1; }
   HRESULT WINAPI GetLCID(LCID* l) override { *l = 1033; return S_OK; }
   HRESULT WINAPI GetItemInfo(LPCOLESTR, DWORD mask, IUnknown** u, ITypeInfo** t) override
   {
      if (t) *t = nullptr;
      if (mask & SCRIPTINFO_IUNKNOWN) { *u = &g_global; }
      return S_OK;
   }
   HRESULT WINAPI GetDocVersionString(BSTR* b) override { *b = SysAllocString(L"1"); return S_OK; }
   HRESULT WINAPI OnScriptTerminate(const VARIANT*, const EXCEPINFO*) override { return S_OK; }
   HRESULT WINAPI OnStateChange(SCRIPTSTATE) override { return S_OK; }
   HRESULT WINAPI OnScriptError(IActiveScriptError* e) override
   {
      EXCEPINFO ei; memset(&ei, 0, sizeof ei);
      DWORD ctx = 0; ULONG line = 0; LONG col = 0;
      e->GetExceptionInfo(&ei);
      e->GetSourcePosition(&ctx, &line, &col);
      g_errors.push_back("{\"t\":" + std::to_string((long)g_now) + kv("during", g_context) + kv("line", (double)line + 1)
         + kv("ctx", (double)ctx) + kv("msg", narrow(ei.bstrDescription)) + kv("code", (double)(unsigned)ei.scode) + "}");
      SysFreeString(ei.bstrDescription); SysFreeString(ei.bstrSource); SysFreeString(ei.bstrHelpFile);
      return S_OK;
   }
   HRESULT WINAPI OnEnterScript() override { return S_OK; }
   HRESULT WINAPI OnLeaveScript() override { return S_OK; }
};
static Site g_site;
static IActiveScript* g_engine;
static IActiveScriptParse* g_parse;
static IDispatch* g_script;

// A script loop that never ends would freeze VPX; report it and quit.
static void hung(int)
{
   static char b[400];
   int n = snprintf(b, sizeof b, "\n{\"fatal\":\"script hung (10 s) in %s at t=%.1fs\"}\n", g_context.c_str(), g_now / 1000);
   if (write(1, b, n) < 0) {}
   _exit(3);
}

static bool callScript(const string& name, const std::vector<Var>& args, bool* found)
{
   wstring w = widen(name);
   LPOLESTR p = (LPOLESTR)w.c_str();
   DISPID id;
   HRESULT hr = g_script->GetIDsOfNames(NOGUID, &p, 1, 0, &id);
   if (found) *found = SUCCEEDED(hr);
   if (FAILED(hr)) return false;
   std::vector<VARIANT> v(args.size());
   for (size_t i = 0; i < args.size(); ++i) v[args.size() - 1 - i] = args[i].v;
   DISPPARAMS dp = { v.data(), nullptr, (UINT)v.size(), 0 };
   string save = g_context;
   g_context = name;
   alarm(10);
   hr = g_script->Invoke(id, NOGUID, 0, DISPATCH_METHOD, &dp, nullptr, nullptr, nullptr);
   alarm(0);
   g_context = save;
   return SUCCEEDED(hr);
}

static bool parse(const string& code, DWORD flags, DWORD ctx, Var* out)
{
   EXCEPINFO ei; memset(&ei, 0, sizeof ei);
   HRESULT hr = g_parse->ParseScriptText(widen(code).c_str(), nullptr, nullptr, nullptr, ctx, 0, flags, out ? &out->v : nullptr, &ei);
   return SUCCEEDED(hr);
}

static HRESULT createObject(const WCHAR* progid, IClassFactory*, IUnknown** obj)
{
   string p = lower(narrow(progid));
   string t = p == "flexdmd.flexdmd" ? "FlexDMD" : p == "b2s.server" ? "B2S" : p == "wmplayer.ocx" ? "Media" : g_pup && p.rfind("pinupplayer.", 0) == 0 ? "PuP" : "";
   if (t.empty()) { logev("createobject-failed", kv("progid", p)); return CLASS_E_CLASSNOTAVAILABLE; }
   Obj* o = new Obj(p, t);
   if (t == "PuP") o->set("getroot", Var(g_pupLate ? string() : g_pupPacks));
   *obj = o;
   return S_OK;
}

// ---- clock ---------------------------------------------------------------
static void moveFlippers()
{
   for (auto it = g_moving.begin(); it != g_moving.end();) {
      if (it->second.second > g_now) { ++it; continue; }
      it->first->set("currentangle", it->first->get(it->second.first));
      it = g_moving.erase(it);
   }
}

static void runUntil(double end, bool stoppable)
{
   g_stop = false;
   while (true) {
      Obj* best = nullptr;
      for (auto* t : g_timers)
         if (t->get(t->enabledKey()).truth() && t->next <= end && (!best || t->next < best->next)) best = t;
      if (!best) { g_now = std::max(g_now, end); moveFlippers(); return; }
      g_now = std::max(g_now, best->next);
      moveFlippers();
      best->next = g_now + best->interval();
      callScript(best->name + "_Timer", {});
      if (g_stop && stoppable) return;
   }
}

static void loadObjects(const string& path)
{
   std::ifstream f(path);
   string line;
   std::vector<std::pair<string, string>> colls;
   while (std::getline(f, line)) {
      if (!line.empty() && line.back() == '\r') line.pop_back();
      if (line.empty() || line[0] == '#') continue;
      std::vector<string> c; std::stringstream ss(line); string x;
      while (std::getline(ss, x, '\t')) c.push_back(x);
      if (c.empty()) continue;
      if (c[0][0] == '@') { colls.emplace_back(c[0].substr(1), c.size() > 1 ? c[1] : ""); continue; }
      if (c.size() < 2) continue;
      auto* o = new Obj(c[0], c[1]);
      o->set("name", Var(c[0]));
      o->set("radius", Var(50.0));
      if (c[1] == "Kicker" || c[1] == "Trigger") { o->set("x", Var(476.0)); o->set("y", Var(1000.0)); } // real spots unknown
      if (c[1] == "Flipper") {
         for (auto& d : std::map<string, double> { { "return", 0.058 }, { "strength", 2200 }, { "elasticity", 0.8 }, { "elasticityfalloff", 0.43 },
                 { "eostorque", 0.75 }, { "eostorqueangle", 6 }, { "rampup", 3 }, { "length", 147 }, { "friction", 0.6 }, { "mass", 1 } })
            o->set(d.first.c_str(), Var(d.second));
         bool r = lower(c[0]).find("right") != string::npos;
         o->set("startangle", Var(r ? -121.0 : 121.0)); o->set("endangle", Var(r ? -70.0 : 70.0)); o->set("currentangle", Var(r ? -121.0 : 121.0));
      }
      if (c.size() > 2) {
         std::stringstream ps(c[2]);
         while (ps >> x) { auto e = x.find('='); if (e != string::npos) { string k = lower(x.substr(0, e)), v = x.substr(e + 1);
            char* q; double d = strtod(v.c_str(), &q); o->write(k, intern(k), *q ? Var(v) : Var(d)); } }
      }
      g_objs[lower(c[0])] = o;
   }
   for (auto& c : colls) {
      auto* o = new Obj(c.first, "Collection");
      std::stringstream ss(c.second); string x;
      while (std::getline(ss, x, ',')) { auto it = g_objs.find(lower(x)); if (it != g_objs.end()) o->items.push_back(it->second); }
      g_objs[lower(c.first)] = o;
   }
   auto* t = new Obj("Table1", "Table");
   t->set("width", Var(952.0)); t->set("height", Var(2162.0)); t->set("filename", Var("BloodMachines")); t->set("showdt", Var(false));
   g_objs["table1"] = t;
   auto* d = new Obj("Debug", "Debug");
   g_objs["debug"] = d;
}

static void drain(std::vector<string>& v, std::ostream& o) { o << "["; for (size_t i = 0; i < v.size(); ++i) o << (i ? "," : "") << v[i]; o << "]"; v.clear(); }

int main(int argc, char** argv)
{
   string script, objects;
   for (int i = 1; i + 1 < argc; i += 2) {
      string k = argv[i], v = argv[i + 1];
      if (k == "--script") script = v;
      else if (k == "--objects") objects = v;
      else if (k == "--core") g_coreDir = v;
      else if (k == "--version") g_version = atoi(v.c_str());
      else if (k == "--pup") g_pup = v == "1";
      else if (k == "--puppacks") g_pupPacks = v;
      else if (k == "--puplate") g_pupLate = v == "1";
      else if (k == "--option") { auto e = v.find('='); g_options[lower(v.substr(0, e))] = atof(v.substr(e + 1).c_str()); }
      else if (k == "--save") { auto e = v.find('='); g_saved[v.substr(0, e)] = v.substr(e + 1); }
   }
   signal(SIGALRM, hung);
   libwinevbs_callbacks_t cb = {};
   cb.log = [](libwinevbs_log_level_t l, const char* f, va_list a) {
      char b[2048]; vsnprintf(b, sizeof b, f, a);
      if (strstr(b, "MsgBox")) logev("msgbox", kv("text", b));
      else if (getenv("BMSIM_DEBUG")) fprintf(stderr, "[vbs %d] %s\n", l, b);
   };
   cb.create_object = createObject;
   libwinevbs_init(&cb);
   loadObjects(objects);

   if (FAILED(CoCreateInstance(CLSID_VBScript_, nullptr, CLSCTX_INPROC_SERVER, IID_IActiveScriptParse, (void**)&g_parse))) { puts("{\"ok\":false,\"fatal\":\"engine\"}"); return 1; }
   g_parse->QueryInterface(IID_IActiveScript, (void**)&g_engine);
   g_engine->SetScriptSite(&g_site);
   g_parse->InitNew();
   g_engine->AddNamedItem(L"Global", SCRIPTITEM_ISVISIBLE | SCRIPTITEM_GLOBALMEMBERS);
   g_engine->SetScriptState(SCRIPTSTATE_STARTED);
   g_engine->GetScriptDispatch(nullptr, &g_script);

   std::ifstream f(script, std::ios::binary);
   std::stringstream ss; ss << f.rdbuf();
   bool ok = parse(ss.str(), SCRIPTTEXT_ISVISIBLE, 1, nullptr);
   if (ok) {
      callScript("PulseTimer_Init", {});
      for (auto& o : std::map<string, Obj*>(g_objs.begin(), g_objs.end()))
         if (o.first != "pulsetimer" && o.first != "pinmametimer" && o.first != "table1" && o.first[0] != '$') callScript(o.second->name + "_Init", {});
      callScript("Table1_Init", {});
      callScript("Table1_OptionEvent", { Var(0) });
   }
   std::cout << "{\"ok\":" << (ok ? "true" : "false") << ",\"errors\":"; drain(g_errors, std::cout); std::cout << "}" << std::endl;

   string line;
   while (std::getline(std::cin, line)) {
      std::stringstream in(line); string c; in >> c;
      string rest; std::getline(in, rest); if (!rest.empty()) rest.erase(0, 1);
      std::ostream& o = std::cout;
      size_t errs = g_errors.size();
      o << "{";
      if (c == "eval") {
         Var r; string save = g_context; g_context = "eval";
         parse(rest, SCRIPTTEXT_ISEXPRESSION, 2, &r);
         g_context = save;
         o << "\"v\":" << json(r);
      }
      else if (c == "exec") { string save = g_context; g_context = "exec"; parse(rest, SCRIPTTEXT_ISVISIBLE, 2, nullptr); g_context = save; o << "\"v\":null"; }
      else if (c == "event") { // event <sub> <ballId|0> [int args]
         std::stringstream a(rest); string sub; int ball = 0; a >> sub >> ball;
         std::vector<Var> args; int x; while (a >> x) args.emplace_back(x);
         if (ball) for (auto* b : g_balls) if ((int)b->get("id").num() == ball) g_active = b;
         bool found = false; callScript(sub, args, &found);
         o << "\"v\":" << (found ? "true" : "false");
      }
      else if (c == "run") { double ms = atof(rest.c_str()); runUntil(g_now + ms, true); o << "\"v\":" << (long)g_now; }
      else if (c == "ballset") { // ballset <id> <prop> <num|str>
         std::stringstream a(rest); int id; string p, v; a >> id >> p >> v;
         char* q; double d = strtod(v.c_str(), &q);
         for (auto* b : g_balls) if ((int)b->get("id").num() == id) b->props[intern(p)] = *q ? Var(v) : Var(d);
         o << "\"v\":null";
      }
      else if (c == "balls") {
         o << "\"v\":[";
         for (size_t i = 0; i < g_balls.size(); ++i) o << (i ? "," : "") << "{\"id\":" << json(g_balls[i]->get("id")) << ",\"at\":" << json(g_balls[i]->get("at")) << "}";
         o << "]";
      }
      else if (c == "dmd") { // visible actors
         o << "\"v\":{"; bool first = true;
         for (auto& k : std::map<string, Obj*>(g_objs.begin(), g_objs.end()))
            if (k.first.rfind("$dmd.", 0) == 0 && k.second->type != "Group" && k.second->get("visible").truth()) {
               o << (first ? "" : ",") << jstr(k.first.substr(5)) << ":" << jstr(k.second->type == "Label" ? k.second->get("text").str() : "<" + k.second->type + ">");
               first = false;
            }
         o << "}";
      }
      else if (c == "timers") {
         o << "\"v\":["; bool first = true;
         for (auto* t : g_timers) if (t->get(t->enabledKey()).truth()) { o << (first ? "" : ",") << "[" << jstr(t->name) << "," << t->interval() << "]"; first = false; }
         o << "]";
      }
      else if (c == "option") { // option <name>=<value>: changed in the menu
         auto e = rest.find('=');
         g_options[lower(rest.substr(0, e))] = atof(rest.substr(e + 1).c_str());
         callScript("Table1_OptionEvent", { Var(1) }); callScript("Table1_OptionEvent", { Var(3) });
         o << "\"v\":null";
      }
      else if (c == "objects") { // every property that was set, of every object
         o << "\"v\":{"; bool first = true;
         for (auto& k : std::map<string, Obj*>(g_objs.begin(), g_objs.end()))
            for (auto& pr : k.second->props) {
               o << (first ? "" : ",") << jstr(k.first + "." + g_names[pr.first]) << ":" << json(pr.second);
               first = false;
            }
         o << "}";
      }
      else if (c == "lock") { o << "\"v\":[" << g_lockDepth << "," << g_lockMax << "]"; }
      else if (c == "saved") { o << "\"v\":{"; bool first = true; for (auto& s : g_saved) { o << (first ? "" : ",") << jstr(s.first) << ":" << jstr(s.second); first = false; } o << "}"; }
      else if (c == "unknown") { o << "\"v\":["; bool first = true; for (auto& s : g_unknownProps) { o << (first ? "" : ",") << jstr(s); first = false; } o << "]"; }
      else if (c == "quit") return 0;
      else o << "\"v\":null";
      (void)errs;
      o << ",\"now\":" << (long)g_now << ",\"log\":"; drain(g_log, o);
      o << ",\"errors\":"; drain(g_errors, o);
      o << "}" << std::endl;
   }
   return 0;
}
