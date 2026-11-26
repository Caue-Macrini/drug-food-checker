"""Read-only queries over the complete FooDrugs database and its derived indexes."""
import json, os, sqlite3
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote
from foodrugs_full import norm
from services import adjusted_risk
import risk_rules as R
import pt_names as N
import term_filter as TF
import term_links as TL

VERSION='foodrugs-4.0.0-completa'
PATH=Path(os.getenv('FOODRUGS_DB',str(Path(__file__).resolve().parents[1]/'.local-data/foodrugs-v4.sqlite')))
@contextmanager
def connection():
    c=sqlite3.connect(PATH.resolve().as_uri()+'?mode=ro',uri=True,timeout=30)
    c.row_factory=sqlite3.Row
    try:yield c
    finally:c.close()

def metadata():
    with connection() as c:return json.loads(c.execute("SELECT value FROM _metadata WHERE key='manifest'").fetchone()[0])
def coverage():
    with connection() as c:return json.loads(c.execute("SELECT value FROM _metadata WHERE key='coverage'").fetchone()[0])

def entity_id(value,kind):
    prefix='fd:'+kind+':'
    if not value.startswith(prefix) or not value[len(prefix):].isdigit():raise ValueError('Identificador FooDrugs inválido')
    return int(value[len(prefix):])

def brand_aliases(c):
    """True when the CMED brand-name aliases (cmed_marcas.py aplicar) are installed."""
    return any(r[1]=='source' for r in c.execute('PRAGMA table_info(_aliases)'))

def search(kind,term):
    table='_drugs' if kind=='d' else '_foods';q=norm(term)
    hide,hp=TF.sql(kind,'e.norm')
    with connection() as c:
        if not q:rows=c.execute(f'SELECT * FROM {table} e WHERE 1=1{hide} ORDER BY occurrences DESC,id LIMIT 12',hp).fetchall()
        else:
            rows=c.execute(f'''SELECT DISTINCT e.* FROM {table} e WHERE (e.norm=? OR e.id IN
                (SELECT entity_id FROM _aliases WHERE kind=? AND term=?)){hide} ORDER BY e.occurrences DESC LIMIT 12''',(q,kind,q,*hp)).fetchall()
            if len(rows)<12:
                extra=c.execute(f'''SELECT * FROM {table} e WHERE norm>=? AND norm<?{hide}
                    ORDER BY occurrences DESC LIMIT 24''',(q,q+'\uffff',*hp)).fetchall()
                if len(q)>=3:
                    # Prefix match on Portuguese labels and brand names, so "mare" already suggests Marevan.
                    extra=list(extra)+c.execute(f'''SELECT * FROM {table} e WHERE e.id IN (SELECT entity_id FROM _aliases
                        WHERE kind=? AND term>=? AND term<?){hide} ORDER BY occurrences DESC LIMIT 12''',(kind,q,q+'\uffff',*hp)).fetchall()
                known={r['id'] for r in rows};rows=list(rows)
                for r in sorted(extra,key=lambda r:-r['occurrences']):
                    if r['id'] not in known:known.add(r['id']);rows.append(r)
            if not rows:
                # Parameterized substring fallback; original entity terms are never rewritten.
                rows=c.execute(f'SELECT * FROM {table} e WHERE instr(norm,?)>0{hide} ORDER BY occurrences DESC LIMIT 12',(q,*hp)).fetchall()
        rows=rows[:12];via={}
        if q and kind=='d' and rows and brand_aliases(c):
            ids=[r['id'] for r in rows]
            for r in c.execute(f'''SELECT entity_id,label FROM _aliases WHERE kind='d' AND source='cmed' AND term>=? AND term<?
                AND entity_id IN ({','.join('?'*len(ids))}) ORDER BY length(term)''',(q,q+'\uffff',*ids)):
                via.setdefault(r['entity_id'],r['label'])
            # Only explain the match when the user did not type the substance itself.
            via={i:v for i,v in via.items() if not any(norm(x).startswith(q) for r in rows if r['id']==i for x in (r['name'],N.display(r['name'])))}
        return [{'id':f'fd:{kind}:{r["id"]}','name':N.display(r['name']),'original':r['name'],'score':100 if r['norm']==q else 90,
                 **({'via':via[r['id']]} if r['id'] in via else {})} for r in rows]

def foods(c,drug_id,offset=0,limit=12):
    level='r.level' if has_rules(c) else 'NULL'
    join=' LEFT JOIN _pair_risk r ON r.drug_id=p.drug_id AND r.food_id=p.food_id' if has_rules(c) else ''
    hide,hp=TF.sql('f','f.norm')
    rows=c.execute(f'SELECT f.id,f.name,p.records,{level} AS level FROM _pairs p JOIN _foods f ON f.id=p.food_id{join} WHERE p.drug_id=?{hide} ORDER BY p.records DESC,f.id LIMIT ? OFFSET ?',(drug_id,*hp,limit,offset)).fetchall()
    total=c.execute(f'SELECT count(*) FROM _pairs p JOIN _foods f ON f.id=p.food_id WHERE p.drug_id=?{hide}',(drug_id,*hp)).fetchone()[0]
    return {'items':[{'id':f'fd:f:{r["id"]}','name':N.display(r['name']),'original':r['name'],'records':r['records'],'level':r['level']} for r in rows],'total':total,'offset':offset,'limit':limit}

def library(term='',drug_id=None,offset=0,limit=12):
    q=norm(term)
    with connection() as c:
        condition='1=1';params=[]
        if drug_id:condition='d.id=?';params=[entity_id(drug_id,'d')]
        elif q:
            condition='''(instr(d.norm,?)>0 OR d.id IN (SELECT entity_id FROM _aliases WHERE kind='d' AND instr(term,?)>0)
                OR d.id IN (SELECT p.drug_id FROM _pairs p WHERE p.food_id IN
                (SELECT id FROM _foods WHERE instr(norm,?)>0 UNION SELECT entity_id FROM _aliases WHERE kind='f' AND instr(term,?)>0)))''';params=[q]*4
        if not drug_id:
            hide,hp=TF.sql('d','d.norm');condition='('+condition+')'+hide;params=[*params,*hp]
        total=c.execute('SELECT count(*) FROM _drugs d WHERE '+condition,params).fetchone()[0]
        rows=c.execute('SELECT d.* FROM _drugs d WHERE '+condition+' ORDER BY d.occurrences DESC,d.id LIMIT ? OFFSET ?',[*params,limit,offset]).fetchall()
        items=[]
        for r in rows:
            f=foods(c,r['id'])
            aliases=[a[0] for a in c.execute("SELECT label FROM _aliases WHERE kind='d' AND entity_id=? LIMIT 10",(r['id'],))]
            items.append({'id':f'fd:d:{r["id"]}','name':N.display(r['name']),'original':r['name'],'aliases':aliases,'foods':f['items'],'food_total':f['total'],'records':r['occurrences']})
        counts=json.loads(c.execute("SELECT value FROM _metadata WHERE key='coverage'").fetchone()[0])
        return {'counts':counts,'total':total,'offset':offset,'limit':limit,'items':items,'dataset':VERSION}

def get_foods(drug_id,offset=0):
    with connection() as c:return foods(c,entity_id(drug_id,'d'),offset)

def source_url(row):
    for key in ('url','URL','link','reference_url'):
        v=str(row.get(key) or '')
        if v.startswith('https://'):return v
        if v.startswith('http://'):return 'https://'+v[7:]
    return 'https://doi.org/10.5281/zenodo.8192515'

def has_rules(c):
    """Rules version that produced the derived risk tables, or None when they are not installed."""
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='_pair_risk'").fetchone():return None
    row=c.execute("SELECT value FROM _metadata WHERE key='risk_rules'").fetchone()
    return json.loads(row[0]).get('rules') if row else None

def pair_stats(c,d,f):
    row=c.execute('SELECT * FROM _pair_risk WHERE drug_id=? AND food_id=?',(d,f)).fetchone()
    if not row:return None
    stats=dict(row)
    # Direction of pharmacokinetic changes, aggregated over the interaction sentences.
    inc,dec=c.execute('''SELECT coalesce(sum(s.flags&64>0),0),coalesce(sum(s.flags&128>0),0) FROM _tm t JOIN _tm_signal s ON s.source_id=t.source_id
        WHERE t.drug_id=? AND t.food_id=? AND s.category=1 AND s.flags&1''',(d,f)).fetchone()
    stats['increase'],stats['decrease']=inc,dec
    return stats

def explain(stats,drug,food):
    """Simplified explanation (RF010) assembled from the mechanisms detected in the sentences."""
    if not stats or not stats['interaction_docs']:return '',[], 'Não identificado'
    codes=[m for m in (stats['mechanisms'] or '').split(',') if m]
    mechanisms=R.mechanism_text(codes)
    parts=[]
    if stats['pk_docs']:
        # The sentences do not say reliably which of the two changes the other, so the text names both.
        if stats['increase']>stats['decrease']:parts.append(f'Os estudos descrevem aumento da concentração no sangue quando {drug} e {food} são usados juntos, o que pode intensificar efeitos, inclusive os colaterais.')
        elif stats['decrease']>stats['increase']:parts.append(f'Os estudos descrevem redução da absorção ou da concentração no sangue quando {drug} e {food} são usados juntos, o que pode diminuir o efeito esperado.')
        else:parts.append(f'Os estudos descrevem que, usados juntos, {drug} e {food} podem alterar a forma como o corpo absorve ou elimina um ao outro.')
    if stats['pd_docs']:parts.append(f'Também há trechos indicando que os efeitos de {drug} e {food} podem se somar ou se opor.')
    if not parts:parts.append(f'Os trechos descrevem uma possível interação entre {drug} e {food}, ou trazem recomendações sobre o uso conjunto.')
    # The type also follows from the mechanism detected (e.g. vitamin K antagonism is pharmacodynamic).
    pk=stats['pk_docs'] or any(m in R.PK_MECHANISMS for m in codes);pd=stats['pd_docs'] or any(m in R.PD_MECHANISMS for m in codes)
    kind=('Farmacocinética e farmacodinâmica' if pk and pd else 'Farmacocinética (absorção, metabolismo ou eliminação)' if pk
        else 'Farmacodinâmica (efeito do medicamento)' if pd else 'Descrita no texto, sem mecanismo identificado')
    return ' '.join(parts),mechanisms,kind

def basis(stats,level,found):
    if not found:return ['Nenhum registro deste par na FooDrugs 4.0.0. O resultado aparece em cinza, sem classificação de risco: a ausência de registro não comprova segurança.']
    items=[]
    if stats['curated_level'] is not None:
        items.append(f'Uma monografia do Drugs.com incluída na FooDrugs classifica esta interação como {N.severity(stats["curated_label"])}. Fontes com gravidade explícita têm prioridade.')
    n=lambda v:f'{v:,}'.replace(',','.')
    docs=lambda v:n(v)+(' documento' if v==1 else ' documentos')
    items.append(f'{n(stats["interaction_records"])} de {n(stats["records"])} {"trecho" if stats["records"]==1 else "trechos"} ({docs(stats["interaction_docs"])}) {"descreve" if stats["interaction_records"]==1 else "descrevem"} interação.')
    if stats['strong_docs']:items.append(f'{docs(stats["strong_docs"])} {"traz" if stats["strong_docs"]==1 else "trazem"} aviso forte (evitar, contraindicado ou efeito grave).')
    if stats['no_effect_docs']:items.append(f'{docs(stats["no_effect_docs"])} {"relata" if stats["no_effect_docs"]==1 else "relatam"} ausência de efeito relevante.')
    if stats['curated_level'] is None:
        rule={2:'Regra: 2 ou mais documentos com aviso forte → Risco elevado.',1:'Regra: ao menos 1 documento descreve interação → Atenção.',
              0:'Regra: nenhum documento descreve interação, ou estudos sem efeito são maioria → Nenhuma interação identificada (não significa que seja seguro).'}[stats['level']]
        items.append(rule)
    return items

_SYN={k:[{norm(t) for t in g} for g in v] for k,v in TL.SYNONYMS.items()}
_TABLE={'d':'_drugs','f':'_foods'}

def _q(values):return ','.join('?'*len(values))

def _ids(c,kind,terms):
    """Entity ids for normalized terms, each widened to its synonym group."""
    wanted=set()
    for t in terms:
        t=norm(t);wanted|=next((g for g in _SYN[kind] if t in g),{t})
    wanted=sorted(wanted)
    return sorted(r[0] for r in c.execute(f'SELECT id FROM {_TABLE[kind]} WHERE norm IN ({_q(wanted)})',wanted)) if wanted else []

def _group(c,kind,eid):
    row=c.execute(f'SELECT norm FROM {_TABLE[kind]} WHERE id=?',(eid,)).fetchone()
    return sorted(set(_ids(c,kind,[row[0]]))|{eid}) if row else [eid]

def _aggregate(c,dids,fids):
    """Risk statistics pooled over every pair in dids x fids (synonyms or an inferred link)."""
    rows=[dict(r) for r in c.execute(f'SELECT * FROM _pair_risk WHERE drug_id IN ({_q(dids)}) AND food_id IN ({_q(fids)})',(*dids,*fids))]
    if not rows:return None
    curated=max((r for r in rows if r['curated_level'] is not None),key=lambda r:r['curated_level'],default=None)
    stats={k:sum(r[k] for r in rows) for k in ('records','interaction_records','interaction_docs','strong_docs','no_effect_docs','pk_docs','pd_docs')}
    stats.update(level=max(r['level'] for r in rows),curated_level=curated['curated_level'] if curated else None,
        curated_label=curated['curated_label'] if curated else '',mechanisms=','.join(sorted({m for r in rows for m in (r['mechanisms'] or '').split(',') if m})),
        pairs=[(r['drug_id'],r['food_id']) for r in rows])
    inc,dec=c.execute(f'''SELECT coalesce(sum(s.flags&64>0),0),coalesce(sum(s.flags&128>0),0) FROM _tm t JOIN _tm_signal s ON s.source_id=t.source_id
        WHERE t.drug_id IN ({_q(dids)}) AND t.food_id IN ({_q(fids)}) AND s.category=1 AND s.flags&1''',(*dids,*fids)).fetchone()
    stats['increase'],stats['decrease']=inc,dec
    return stats

def _infer(c,D,F):
    """Best indirect evidence: the drug's class with the food, or the drug with a component of the food."""
    names=lambda kind,ids:[r[0] for r in c.execute(f'SELECT norm FROM {_TABLE[kind]} WHERE id IN ({_q(ids)})',ids)]
    options=[('classe',cls,_ids(c,'d',[cls]),F) for n in names('d',D) for cls in TL.CLASSES.get(n,[])]
    options+=[('componente',comp,D,_ids(c,'f',[comp])) for n in names('f',F) for comp in TL.COMPONENTS.get(n,[])]
    best=None
    for kind,via,dd,ff in options:
        if not dd or not ff:continue
        st=_aggregate(c,dd,ff)
        if not st or st['level']<1 or st['no_effect_docs']>st['interaction_docs']:continue
        key=(st['level'],st['curated_level'] is not None,st['interaction_docs'])
        if not best or key>best[0]:
            ids=dd if kind=='classe' else ff;table=_TABLE['d' if kind=='classe' else 'f']
            # Name the link with the curated term itself when present (e.g. "Vitamin K"), else the most cited variant.
            name=c.execute(f'SELECT name FROM {table} WHERE id IN ({_q(ids)}) ORDER BY norm=? DESC,occurrences DESC LIMIT 1',(*ids,norm(via))).fetchone()[0]
            best=(key,st,{'type':kind,'via':N.display(name),'via_original':name,'level':st['level']})
    return (best[1],best[2]) if best else (None,None)

def notes(inferred,dnames,fnames,d,f,dname,fname):
    """Lines that explain pooled synonyms or an inferred link, shown before the rule basis."""
    if inferred:
        what=('a classe do medicamento' if inferred['type']=='classe' else 'um componente do alimento')
        return [f'Resultado inferido por {what} ({inferred["via"]}): não há registro direto deste par na FooDrugs. Os trechos abaixo tratam de '
                f'{", ".join(sorted(set(dnames.values())))} com {", ".join(sorted(set(fnames.values())))}.',
                'Regra: resultados inferidos são limitados a Atenção, porque a evidência não trata do par exato.']
    others=sorted({v for k,v in dnames.items() if k!=d}|{v for k,v in fnames.items() if k!=f})
    return [f'Inclui registros de termos equivalentes na base: {", ".join(others)}.'] if others else []

def evidence(drug_id,food_id,offset=0,limit=20,profile=None,personalize=False):
    d=entity_id(drug_id,'d');f=entity_id(food_id,'f')
    with connection() as c:
        drug=c.execute('SELECT name FROM _drugs WHERE id=?',(d,)).fetchone();food=c.execute('SELECT name FROM _foods WHERE id=?',(f,)).fetchone()
        if not drug or not food:raise ValueError('Termo não encontrado')
        drug_pt,food_pt=N.display(drug[0]),N.display(food[0])
        dname=drug_pt.lower() if N.pt(drug[0]) else drug_pt;fname=food_pt.lower() if N.pt(food[0]) else food_pt
        rules=has_rules(c)
        D,F=(_group(c,'d',d),_group(c,'f',f)) if rules else ([d],[f])
        direct=_aggregate(c,D,F) if rules else None
        inferred=None;stats=direct
        # No inference for terms hidden as noise (e.g. "water" is not a food): they can only show their own records.
        noise=norm(drug[0]) in TF.hidden('d') or norm(food[0]) in TF.hidden('f')
        if rules and not noise and (direct is None or (direct['level']<1 and not direct['no_effect_docs'])):
            st,info=_infer(c,D,F)
            if st:stats,inferred=st,info
        if rules and direct is None and not inferred and c.execute(f'SELECT 1 FROM _pairs WHERE drug_id IN ({_q(D)}) AND food_id IN ({_q(F)}) LIMIT 1',(*D,*F)).fetchone():
            rules=None  # pair missing from the risk tables: show it unclassified
        if rules:
            total=stats['records'] if stats else 0;pairs=stats['pairs'] if stats else []
        else:
            row=c.execute('SELECT records FROM _pairs WHERE drug_id=? AND food_id=?',(d,f)).fetchone()
            total=row[0] if row else 0;pairs=[(d,f)] if row else []
        PD=sorted({p[0] for p in pairs}) or [d];PF=sorted({p[1] for p in pairs}) or [f]
        if rules:
            rows=c.execute(f'''SELECT t.*,s.category,s.flags,s.mechanisms AS signal_mechanisms,s.curated,s.curated_label FROM _tm t JOIN _tm_signal s ON s.source_id=t.source_id
                WHERE t.drug_id IN ({_q(PD)}) AND t.food_id IN ({_q(PF)}) ORDER BY (s.curated IS NOT NULL) DESC,CASE s.category WHEN 1 THEN 0 WHEN 2 THEN 1 ELSE 2 END,(s.flags&8>0) DESC,t.source_id LIMIT ? OFFSET ?''',(*PD,*PF,limit,offset)).fetchall()
        else:
            rows=c.execute('SELECT t.*,NULL AS category,0 AS flags,"" AS signal_mechanisms,NULL AS curated,"" AS curated_label FROM _tm t WHERE drug_id=? AND food_id=? ORDER BY source_id LIMIT ? OFFSET ?',(d,f,limit,offset)).fetchall()
        found=bool(total)
        dnames={i:N.display(n) for i,n in c.execute(f'SELECT id,name FROM _drugs WHERE id IN ({_q(PD)})',PD)}
        fnames={i:N.display(n) for i,n in c.execute(f'SELECT id,name FROM _foods WHERE id IN ({_q(PF)})',PF)}
        if rules:
            raw_level=stats['level'] if stats else 0
            base=min(raw_level,TL.LEVEL_CAP) if inferred else raw_level
            via=(inferred or {}).get('via','')
            if inferred and N.pt(inferred['via_original']):via=via[:1].lower()+via[1:]  # "vitamina K", not "vitamina k"
            if inferred and inferred['type']=='classe':explanation,mechanisms,kind=explain(stats,via,fname)
            elif inferred:explanation,mechanisms,kind=explain(stats,dname,via)
            else:explanation,mechanisms,kind=explain(stats,dname,fname)
            flags=R.drug_flags(drug[0],(stats or {}).get('mechanisms') or '')
            # TCC, Tabela 2: modifiers intensify an identified interaction (base >= 1); they do not
            # create one, so absent pairs and pairs without described interaction stay at level 0 (shown in neutral grey).
            level,modifiers=adjusted_risk(base,profile or {},flags) if found and base>=1 else (base,[])
            summary=R.verdict(level,base,found,dname,fname,stats or {})
            if inferred:
                link=(f'{dname} pertence à classe {via}, e há registro de interação entre {via} e {fname}' if inferred['type']=='classe'
                      else f'{fname} é fonte de {via}, e há registro de interação entre {dname} e {via}')
                summary={**summary,'answer':f'Não há registro direto de {dname} com {fname}, mas {link}.'}
        else:
            base=level=None;explanation,mechanisms,kind='',[],'Mineração de texto (FooDrugs)';modifiers=[];summary=None
        records=[]
        for r in rows:
            raw=c.execute('SELECT * FROM TM_interactions WHERE TM_interactions_ID=?',(r['source_id'],)).fetchone()
            doc=c.execute('SELECT * FROM texts WHERE texts_ID=?',(r['text_id'],)).fetchone();doc=dict(doc) if doc else {}
            content=next((str(doc[k]) for k in ('text','content','abstract','document') if doc.get(k)), '')
            start=raw['start_index'] or 0;end=raw['end_index'] or start+600
            snippet=content[max(0,start):min(len(content),start+min(max(end-start,1),600))]
            category=r['category'];record_mechanisms=R.mechanism_text([m for m in (r['signal_mechanisms'] or '').split(',') if m])
            records.append({'id':f'fd:tm:{r["source_id"]}','source_record_id':str(r['source_id']),'source_text_id':str(r['text_id']),
                'drug':dnames.get(r['drug_id'],drug_pt),'food':fnames.get(r['food_id'],food_pt),'base_risk':base,'adjusted_risk':level,'reviewed':False,
                'risk_basis':'Derivado por regras explícitas sobre os trechos da FooDrugs ('+rules+').' if rules else '','modifiers':modifiers,
                'signal':{R.MENTION:'mencao',R.INTERACTION:'interacao',R.NO_EFFECT:'sem_efeito'}.get(category,'nao_classificado'),
                'signal_label':R.SIGNAL_LABELS.get(category,'Não classificado'),'signal_detail':R.signal_detail(category,r['flags'] or 0,N.severity(r['curated_label'] or '')) if category is not None else '',
                'evidence_status':'Trecho extraído automaticamente pela FooDrugs; classificação por regras do sistema, sem validação clínica independente.',
                'mechanism':(record_mechanisms[0][0].upper()+record_mechanisms[0][1:]+'.') if record_mechanisms else 'Não descrito neste trecho.','compound':'Não especificado na fonte',
                'interaction_type':kind,'explanation':explanation or 'A FooDrugs registrou estes termos em um contexto textual.',
                'recommendation':summary['recommendation'] if summary else 'Examine o documento original com um profissional.',
                'guidance':summary['title'] if summary else 'Requer avaliação da evidência','reference_title':f'FooDrugs · registro {r["source_id"]} · documento {r["text_id"]}',
                'reference_url':source_url(doc),'source':'FooDrugs 4.0.0 · IMDEA Food Institute · CC BY 4.0','version':VERSION,
                'source_excerpt':snippet,'citation':str(doc.get('citation') or ''),'source_document':{k:str(v)[:600] for k,v in doc.items() if v is not None and k not in ('text','content','abstract','document')}})
        return {'drug':drug_pt,'food':food_pt,'drug_original':drug[0],'food_original':food[0],'drug_id':drug_id,'food_id':food_id,'found':found,'risk':level,'base_risk':base,'unclassified':found and not rules,
            'verdict':summary,'explanation':explanation,'mechanisms':mechanisms,'interaction_type':kind,'inferred':inferred,
            'equivalents':{'drug':sorted(v for k,v in dnames.items() if k!=d),'food':sorted(v for k,v in fnames.items() if k!=f)} if not inferred else {'drug':[],'food':[]},
            'basis':(notes(inferred,dnames,fnames,d,f,dname,fname)+basis(stats,raw_level,found)+([f'Perfil clínico (Tabela 2 do TCC): +{len(modifiers)} → {R.LEVEL_NAMES[level]}.'] if modifiers else [])) if rules else [],
            'strength':R.strength(stats['curated_level'],stats['interaction_docs']) if stats else '','modifiers':modifiers,
            'stats':{**{k:stats[k] for k in ('records','interaction_records','interaction_docs','strong_docs','no_effect_docs')},'curated_label':N.severity(stats['curated_label'])} if stats else None,
            'rules_version':rules,'personalization':{'requested':bool(personalize),'profile_filled':bool(profile)},'evidence':records,
            'evidence_total':total,'evidence_offset':offset,'dataset':VERSION,'personalized':bool(modifiers),
            'heuristic':'Classificação derivada por regras explícitas e auditáveis sobre os trechos da FooDrugs (TCC, p. 31). Não é validação clínica.',
            'notice':'Ausência de registro não comprova segurança. Não altere seu tratamento sem orientação profissional.'}

def drug_info(drug_id):
    """Display data for one medicine identifier (used by "Meus remédios")."""
    d=entity_id(drug_id,'d')
    with connection() as c:row=c.execute('SELECT name FROM _drugs WHERE id=?',(d,)).fetchone()
    if not row:raise ValueError('Medicamento não encontrado')
    return {'id':drug_id,'name':N.display(row[0]),'original':row[0]}

GENERIC_FOODS={norm(x) for x in ('food','foods','diet','diets','meal','meals','fruit','fruits','beverage','beverages','juice',
    'fruit juice','vegetables','drink','drinks','nutrition','feeding','fasting','fed','fasted')}

def attention(drug_ids,per_drug=12,limit=40):
    """Foods with an identified interaction (level >= 1) for any of the medicines, merged by food.
    Base levels only: profile modifiers are applied when a specific pair is opened."""
    out={}
    hide,hp=TF.sql('f','f.norm')
    with connection() as c:
        if not has_rules(c):return []
        for did in drug_ids:
            d=entity_id(did,'d')
            for r in c.execute(f'''SELECT f.id,f.name,f.norm,r.level,r.records FROM _pair_risk r JOIN _foods f ON f.id=r.food_id
                WHERE r.drug_id=? AND r.level>=1{hide} ORDER BY r.level DESC,(r.curated_level IS NOT NULL) DESC,r.records DESC LIMIT ?''',(d,*hp,per_drug*2)):
                if r['norm'] in GENERIC_FOODS:continue
                e=out.setdefault(r['id'],{'food_id':f'fd:f:{r["id"]}','name':N.display(r['name']),'original':r['name'],'level':0,'records':0,'drugs':[]})
                if len([x for x in e['drugs'] if x['id']==did]):continue
                e['level']=max(e['level'],r['level']);e['records']+=r['records'];e['drugs'].append({'id':did,'level':r['level']})
    return sorted(out.values(),key=lambda e:(-e['level'],-len(e['drugs']),-e['records']))[:limit]

def table_rows(table,offset=0,limit=25,record=None):
    manifest=metadata()
    if table not in manifest['tables']:raise ValueError('Tabela indisponível')
    schema=manifest['tables'][table];columns=schema['columns']
    with connection() as c:
        where='';params=[]
        if record is not None:
            where=' WHERE "'+columns[0]+'"=?';params=[record]
        rows=c.execute('SELECT * FROM "'+table+'"'+where+' LIMIT ? OFFSET ?',[*params,limit,offset]).fetchall()
        total=c.execute('SELECT count(*) FROM "'+table+'"'+where,params).fetchone()[0] if where else schema['rows']
        # The full originals are stored; browser previews bound long document cells.
        return {'table':table,'columns':columns,'total':total,'offset':offset,'limit':limit,
            'rows':[{k:(str(v)[:600]+'…' if isinstance(v,str) and len(v)>600 else v) for k,v in dict(row).items()} for row in rows]}

def molecular(term='',offset=0,limit=20):
    query=norm(N.english(term) or term);where='';params=[]
    if query:
        where=''' WHERE (cf.cmap_node_id IN (SELECT cmap_node_id FROM cmap WHERE instr(lower(compound),?)>0)
            OR cf.node_id IN (SELECT n.node_id FROM nodes n JOIN sample s ON s.sample_id=n.sample_id WHERE instr(lower(s.treatment),?)>0))'''
        params=[query,query]
    with connection() as c:
        total=c.execute('SELECT count(*) FROM cmap_foodrugs cf'+where,params).fetchone()[0] if query else metadata()['tables']['cmap_foodrugs']['rows']
        # Limit source edges first, then resolve the experimental context.
        rows=c.execute('''SELECT cf.rowid AS source_row,cf.tau,cf.node_id,cf.cmap_node_id,
            cm.compound,cm.pert_type,cm.cell_line,s.sample_id,s.treatment,s.origin_name,s.time_point,s.concentration,
            st.study_id,st.title,st.accession,st.pubmed_id
            FROM (SELECT rowid,* FROM cmap_foodrugs cf'''+where+''' LIMIT ? OFFSET ?) cf
            LEFT JOIN cmap cm ON cm.cmap_node_id=cf.cmap_node_id
            LEFT JOIN nodes n ON n.node_id=cf.node_id
            LEFT JOIN sample s ON s.sample_id=n.sample_id
            LEFT JOIN study st ON st.study_id=s.study_id''',[*params,limit,offset]).fetchall()
        out=[]
        for r in rows:
            r=dict(r)
            for k in ('treatment','compound'):
                if r.get(k) and N.pt(r[k]):r[k+'_original']=r[k];r[k]=N.display(r[k])
            out.append(r)
        return {'total':total,'offset':offset,'limit':limit,'rows':out}
