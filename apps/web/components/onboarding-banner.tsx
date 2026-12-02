"use client";
import {useEffect,useState} from "react";
import Link from "next/link";
import {useTranslations} from "next-intl";
import {ClipboardList, X} from "lucide-react";
import {listOnboarding,type OnboardingState} from "@/lib/onboarding";

const DISMISS_KEY="setu.onboarding-banner.dismissed";

export default function OnboardingBanner({canManage}:{canManage:boolean}){
 const t=useTranslations("Onboarding");const tActions=useTranslations("Common.actions");
 const [state,setState]=useState<OnboardingState|null|undefined>(undefined);
 const [dismissed,setDismissed]=useState(false);
 useEffect(()=>{try{setDismissed(sessionStorage.getItem(DISMISS_KEY)==="1");}catch{/* storage unavailable */}},[]);
 useEffect(()=>{if(canManage)listOnboarding().then(rows=>setState(rows.find(r=>r.status==="IN_PROGRESS")||(!rows.length?null:undefined))).catch(()=>setState(undefined));},[canManage]);
 if(!canManage||state===undefined||dismissed)return null;
 const hide=()=>{setDismissed(true);try{sessionStorage.setItem(DISMISS_KEY,"1");}catch{/* storage unavailable */}};
 return <aside className="onboarding-strip" aria-label={t(state?"continueSetup":"startSetup")}>
  <span className="onboarding-strip-icon" aria-hidden="true"><ClipboardList size={18}/></span>
  <div><strong>{t(state?"continueSetup":"startSetup")}</strong><p>{t("bannerHelp")}</p></div>
  <Link className="button primary" href={"/onboarding"+(state?"?organization="+encodeURIComponent(state.organization_id):"")}>{t(state?"resume":"startSetup")}</Link>
  <button type="button" className="onboarding-strip-close" aria-label={tActions("close")} title={tActions("close")} onClick={hide}><X size={16}/></button>
 </aside>;
}
