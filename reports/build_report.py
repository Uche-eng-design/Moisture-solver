from pathlib import Path
import re, zipfile, tempfile, os
from docx import Document
from docx.shared import Inches, Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from lxml import etree

ROOT=Path(__file__).resolve().parent
REF=ROOT/'report_template.docx'
BODY=ROOT/'report_body.md'
REFS=ROOT/'report_references.md'
OUT=ROOT/'Foundry_Analysis_Workbench_Project_Report.docx'
ASSETS=ROOT/'assets'

def clean_inline(s):
    s=re.sub(r'\*\*(.*?)\*\*',r'\1',s)
    s=s.replace('`','')
    return s.strip()

doc=Document(REF) if REF.exists() else Document()
body=doc._element.body
for child in list(body):
    if child.tag != qn('w:sectPr'):
        body.remove(child)
sec=doc.sections[0]
sec.page_width=Inches(8.268);sec.page_height=Inches(11.693)
sec.top_margin=Inches(1);sec.bottom_margin=Inches(1);sec.left_margin=Inches(1.25);sec.right_margin=Inches(1.25)
sec.header_distance=Inches(.5);sec.footer_distance=Inches(.5);sec.different_first_page_header_footer=True

styles=doc.styles
normal=styles['Normal'];normal.font.name='Times New Roman';normal.font.size=Pt(11.5)
normal._element.rPr.rFonts.set(qn('w:ascii'),'Times New Roman');normal._element.rPr.rFonts.set(qn('w:hAnsi'),'Times New Roman')
normal.paragraph_format.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY;normal.paragraph_format.line_spacing=1.08;normal.paragraph_format.space_after=Pt(4)
for name,size,align in [('Heading 1',14,WD_ALIGN_PARAGRAPH.CENTER),('Heading 2',11.5,WD_ALIGN_PARAGRAPH.LEFT),('Heading 3',11,WD_ALIGN_PARAGRAPH.LEFT)]:
    st=styles[name];st.font.name='Times New Roman';st.font.size=Pt(size);st.font.bold=True
    st._element.rPr.rFonts.set(qn('w:ascii'),'Times New Roman');st._element.rPr.rFonts.set(qn('w:hAnsi'),'Times New Roman')
    st.paragraph_format.alignment=align;st.paragraph_format.keep_with_next=True
    st.paragraph_format.space_before=Pt(0 if name=='Heading 1' else 7);st.paragraph_format.space_after=Pt(7)
try:title_style=styles['Title']
except KeyError:title_style=styles.add_style('Title',1)
title_style.font.name='Times New Roman';title_style.font.size=Pt(18);title_style.font.bold=True
title_style._element.rPr.rFonts.set(qn('w:ascii'),'Times New Roman');title_style._element.rPr.rFonts.set(qn('w:hAnsi'),'Times New Roman')
title_style.paragraph_format.alignment=WD_ALIGN_PARAGRAPH.CENTER;title_style.paragraph_format.keep_with_next=True

props=doc.core_properties
props.title='Development of a Foundry Analysis Workbench for Casting Process Review and Green-Sand Moisture Transport'
props.subject='Software integration, Inspire Cast result acquisition and exploratory transport models'
props.author='Uche Divine';props.last_modified_by='Uche Divine'
props.keywords='foundry; Inspire Cast; HyperView; green sand; moisture transport; heat transfer; validation'

def add_page_field(paragraph):
    fld=OxmlElement('w:fldSimple');fld.set(qn('w:instr'),'PAGE');paragraph._p.append(fld)
for p in list(sec.footer.paragraphs):p._element.getparent().remove(p._element)
fp=sec.footer.add_paragraph();fp.alignment=WD_ALIGN_PARAGRAPH.CENTER
r=fp.add_run();r.font.name='Times New Roman';r.font.size=Pt(9);add_page_field(fp)

def para(text='',align=None,first=True,bold=False,italic=False,size=11.5):
    p=doc.add_paragraph(style='Normal')
    if align is not None:p.alignment=align
    if first and align!=WD_ALIGN_PARAGRAPH.CENTER:p.paragraph_format.first_line_indent=Inches(.25)
    r=p.add_run(clean_inline(text));r.bold=bold;r.italic=italic;r.font.name='Times New Roman';r.font.size=Pt(size)
    r._element.get_or_add_rPr().rFonts.set(qn('w:ascii'),'Times New Roman');r._element.get_or_add_rPr().rFonts.set(qn('w:hAnsi'),'Times New Roman')
    return p
def page():doc.add_page_break()
def shade(cell):
    pr=cell._tc.get_or_add_tcPr();shd=OxmlElement('w:shd');shd.set(qn('w:fill'),'DCE4EA');pr.append(shd)
def add_table(rows):
    t=doc.add_table(rows=1,cols=len(rows[0]));t.style='Table Grid';t.alignment=WD_TABLE_ALIGNMENT.CENTER;t.autofit=False
    hdr=' '.join(rows[0]).lower()
    if len(rows[0])==4:widths=[.92,2.23,1.95,0.67]
    elif 'symbol' in hdr:widths=[.8,3.55,1.42]
    elif 'software area' in hdr:widths=[1.12,2.55,2.10]
    elif 'stage' in hdr:widths=[1.10,2.55,2.12]
    else:widths=[1.05,1.75,2.97]
    for j,x in enumerate(rows[0]):
        c=t.rows[0].cells[j];c.text='';p=c.paragraphs[0];p.paragraph_format.space_after=Pt(1);p.paragraph_format.line_spacing=1.0
        r=p.add_run(clean_inline(x));r.bold=True;r.font.name='Times New Roman';r.font.size=Pt(9)
        shade(c);c.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
        c.width=Inches(widths[j])
    repeat=OxmlElement('w:tblHeader');repeat.set(qn('w:val'),'true');t.rows[0]._tr.get_or_add_trPr().append(repeat)
    for row in rows[1:]:
        cells=t.add_row().cells
        for j,x in enumerate(row):
            c=cells[j];c.text='';p=c.paragraphs[0];p.alignment=WD_ALIGN_PARAGRAPH.LEFT;p.paragraph_format.space_after=Pt(1);p.paragraph_format.line_spacing=1.0
            r=p.add_run(clean_inline(x));r.font.name='Times New Roman';r.font.size=Pt(8.8);c.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
            c.width=Inches(widths[j])
    doc.add_paragraph().paragraph_format.space_after=Pt(1)
    return t

# Cover page follows the sample report's centered title hierarchy.
p=doc.add_paragraph(style='Title');p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.space_before=Pt(55);p.paragraph_format.space_after=Pt(18)
r=p.add_run('DEVELOPMENT OF A FOUNDRY ANALYSIS WORKBENCH FOR CASTING PROCESS REVIEW AND GREEN-SAND MOISTURE TRANSPORT');r.bold=True;r.font.name='Times New Roman';r.font.size=Pt(18)
para('A project report on software integration, data acquisition and exploratory transport models',align=WD_ALIGN_PARAGRAPH.CENTER,first=False,bold=True,size=16).paragraph_format.space_before=Pt(18)
for text,size,bold in [('PROJECT REPORT',13,True),('Submitted by',11,False),('UCHE DIVINE',12,True),('Supervised by',11,False),('DR. CYNTHIA ABIMA',12,True),('Nigerian Foundries Limited',11,True),('Department of Mechanical Engineering',11,False),('University of Nigeria, Nsukka',11,False),('November 2026',11,False)]:
    p=para(text,align=WD_ALIGN_PARAGRAPH.CENTER,first=False,bold=bold,size=size);p.paragraph_format.space_before=Pt(8)
page()

doc.add_paragraph('CERTIFICATION AND APPROVAL',style='Heading 1')
para('I, Uche Divine, hereby certify that this project report titled “Development of a Foundry Analysis Workbench for Casting Process Review and Green-Sand Moisture Transport” records the work undertaken to expand the original vent-efficiency calculator into a wider casting-analysis workbench. The report distinguishes implemented software from exploratory physical models and from functions that still require validation. I declare that the account presented here is based on the development record and technical materials available at the time of writing.',first=False)
for text,bold in [('Certified by',True),('______________________________\t________________',False),('UCHE DIVINE\tDate',True),('Approved by',True),('______________________________',False),('DR. CYNTHIA ABIMA',True),('Project Supervisor',False),('Date: __________________',False)]:para(text,first=False,bold=bold)
page();doc.add_paragraph('DEDICATION',style='Heading 1')
para('To everyone who has encouraged me to keep asking how a useful engineering idea can be made into a tool that people can inspect, test and improve.',first=False,italic=True)
page();doc.add_paragraph('ACKNOWLEDGEMENT',style='Heading 1')
para('I am grateful for the opportunity to work with Inspire Cast and to study the practical questions that arise in a foundry when heat, mould properties, gas movement and casting defects meet. The work drew on the foundry project report that preceded this software effort, on the help files for Inspire Cast and HyperView, and on published research in foundry sand, heat transfer and water transport.')
para('I also acknowledge the engineers, researchers and software developers whose methods and published findings made it possible to frame this work as a staged engineering project. The names and sources used in this report are recorded in the references. I have kept the limits of the current model visible because the next step depends on real Cast results and independent measurements, not on code alone.')
para('Uche Divine\nNigerian Foundries Limited\nNovember 2026',first=False,align=WD_ALIGN_PARAGRAPH.RIGHT)
page();doc.add_paragraph('ABSTRACT',style='Heading 1')
abstract=[
'This report presents the development of a desktop workbench intended to connect casting-process review with exploratory analysis of heat and moisture transport in green-sand moulds. The work began with a vent-efficiency calculator and grew into a Python application that retains the existing vent screen while adding project records, material and geometry inputs, Cast data import, validation comparisons, moisture-model prototypes and solver-link tools. The central problem is that a useful local estimate of evaporation, condensation and vapour movement requires spatially and temporally resolved thermal data, well-characterised sand properties and a defensible transport model. Inspire Cast result access, mould permeability and moisture state are not automatic or universal inputs, so a prediction cannot be trusted simply because the software returns a field or rate.',
'The method used was staged software development and review. Existing foundry workflows were examined; published work on moisture-condensed layers, thermal conductivity, permeability, grain geometry and mould curvature was reviewed; and the user interface was extended to import point histories and compatible tables, join sensor histories to location files, inspect result coverage and map selected HyperView temperature fields into model boundaries. A generated HyperView 2024.1 Tcl script now queries nodal Temperature across every simulation frame in the active subcase of an already loaded H3D and writes a CSV plus a result-type inventory. A separate 2025.1 Cast script can request documented simulation stages and record H3D files in a manifest when the relevant output preference is enabled. Neither route has been validated against a representative Cast result file in this work.',
'The workbench includes a one-dimensional planar moisture prototype and an experimental structured-grid three-dimensional prototype. Both combine conduction, local liquid-vapour equilibrium using the IAPWS-IF97 saturation relation, latent-energy bookkeeping and ideal-steam Darcy flow. The three-dimensional model additionally supports a voxelised box, cylinder or sphere cavity, user-prescribed cavity vapour-pressure history, axis-aligned permeability components, regional source summaries and temperature-dependent sand heat capacity/conductivity tables. It also includes thermocouple and gravimetric comparison tools and a one-way vent-capacity overlay. These functions support inspection and research; they do not constitute a calibrated or validated production solver.',
'All Python sources compiled in the current development environment and six unit tests passed. A Windows executable and source archive were built. These checks establish packaging and limited code behaviour, not reliable moisture predictions or full Cast compatibility. The main conclusion is that the workbench has reached a useful integration and prototyping stage, but full-field Cast acquisition, numerical efficiency, independent benchmark comparison and measured green-sand validation remain release gates. The next step should be a controlled extraction test using a real Cast H3D and a small instrumented sand benchmark before broader claims are made.'
]
for x in abstract:para(x)
para('Keywords: foundry software; Inspire Cast; HyperView; green sand; moisture-condensed layer; Darcy flow; heat transfer; validation.',first=False,bold=True)
page();doc.add_paragraph('TABLE OF CONTENTS',style='Heading 1')
contents=[('CHAPTER ONE: INTRODUCTION',['1.1 Background and motivation','1.2 Problem statement','1.3 Aim and objectives','1.4 Scope and significance','1.5 Limitations and report structure']),('CHAPTER TWO: LITERATURE REVIEW',['2.1 Moisture movement and condensed-layer formation','2.2 Heat transfer and thermal properties','2.3 Grain geometry, permeability and mould structure','2.4 Geometry-induced interactions','2.5 Thermodynamics and porous-gas flow','2.6 Data extraction and software integration']),('CHAPTER THREE: METHODOLOGY AND SYSTEM DESIGN',['3.1 Development approach','3.2 Workbench architecture','3.3 Cast data paths','3.4 Canonical import and mapping','3.5 Software implementation and interface','3.6 Verification method']),('CHAPTER FOUR: IMPLEMENTED WORK AND PHYSICAL MODELS',['4.1 Vent and casting-analysis functions','4.2 Materials and geometry','4.3 One-dimensional model','4.4 Three-dimensional model','4.5 Regional, validation and vent tools','4.6 Assumptions and excluded physics']),('CHAPTER FIVE: RESULTS AND DISCUSSION',['5.1 What is implemented','5.2 Cast acquisition result','5.3 Verification evidence','5.4 Reliability and performance','5.5 Interpretation of present capability']),('CHAPTER SIX: RECOMMENDATIONS',['6.1 Immediate data-path work','6.2 Solver reliability work','6.3 Experimental validation','6.4 User-interface and release work','6.5 Longer-term development']),('CHAPTER SEVEN: CONCLUSION',[]),('REFERENCES',[])]
for ch,subs in contents:
    p=doc.add_paragraph();p.paragraph_format.left_indent=Inches(.1);p.paragraph_format.space_after=Pt(4);r=p.add_run(ch);r.bold=True;r.font.name='Times New Roman';r.font.size=Pt(11)
    for sub in subs:
        p=doc.add_paragraph();p.paragraph_format.left_indent=Inches(.4);p.paragraph_format.space_after=Pt(2);r=p.add_run(sub);r.font.name='Times New Roman';r.font.size=Pt(10.5)
page()
doc.add_paragraph('LIST OF FIGURES',style='Heading 1')
para('Figure 1. Cast result acquisition and workbench data path.',first=False,size=10.5)
para('Figure 2. Simplified one-dimensional sand column and model boundaries.',first=False,size=10.5)
doc.add_paragraph('LIST OF TABLES',style='Heading 1')
for x in ['Table 1. Main software areas and present status.','Table 2. Principal physical assumptions and their consequences.','Table 3. Development checks and evidence still required.']:
    para(x,first=False,size=10.5)
doc.add_paragraph('NOMENCLATURE',style='Heading 1')
add_table([['Symbol','Meaning','Unit'],['T','Temperature','K or °C'],['t','Physical time','s'],['k','Thermal conductivity','W m⁻¹ K⁻¹'],['K','Intrinsic permeability','m²'],['ρ','Density','kg m⁻³'],['Cp','Specific heat capacity','J kg⁻¹ K⁻¹'],['pᵥ','Water-vapour partial pressure','Pa'],['jᵥ','Vapour mass flux','kg m⁻² s⁻¹'],['L','Latent heat of vaporisation','J kg⁻¹'],['φ','Porosity','–'],['μᵥ','Water-vapour dynamic viscosity','Pa s']])

def render_md(path):
    lines=path.read_text(encoding='utf-8').splitlines();i=0
    while i<len(lines):
        s=lines[i].strip()
        if not s:i+=1;continue
        if s.startswith('# '):
            page();doc.add_paragraph(clean_inline(s[2:]),style='Heading 1');i+=1;continue
        if s.startswith('## '):doc.add_paragraph(clean_inline(s[3:]),style='Heading 2');i+=1;continue
        if s.startswith('### '):doc.add_paragraph(clean_inline(s[4:]),style='Heading 3');i+=1;continue
        if s.startswith('[[FIGURE:'):
            m=re.match(r'\[\[FIGURE:([^|]+)\|(.+)\]\]',s)
            if m:
                doc.add_picture(str(ASSETS/m.group(1)),width=Inches(6.0))
                p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.keep_with_next=True
                r=p.add_run(m.group(2));r.italic=True;r.font.name='Times New Roman';r.font.size=Pt(10)
            i+=1;continue
        if s.startswith('|'):
            raw=[]
            while i<len(lines) and lines[i].strip().startswith('|'):
                cells=[c.strip() for c in lines[i].strip().strip('|').split('|')]
                if not all(re.fullmatch(r':?-{3,}:?',c) for c in cells):raw.append(cells)
                i+=1
            if raw:add_table(raw)
            continue
        if re.match(r'^\d+\.\s+',s):
            m=re.match(r'^(\d+)\.\s+(.*)$',s);p=doc.add_paragraph(style='Normal');p.paragraph_format.left_indent=Inches(.35);p.paragraph_format.first_line_indent=Inches(-.25);p.paragraph_format.space_after=Pt(2)
            r=p.add_run(m.group(1)+'. '+clean_inline(m.group(2)));r.font.name='Times New Roman';r.font.size=Pt(11.5);i+=1;continue
        if s.startswith('- '):
            p=doc.add_paragraph(style='Normal');p.paragraph_format.left_indent=Inches(.35);p.paragraph_format.first_line_indent=Inches(-.2);r=p.add_run('• '+clean_inline(s[2:]));r.font.name='Times New Roman';r.font.size=Pt(11.5);i+=1;continue
        para(s);i+=1

render_md(BODY)
page();doc.add_paragraph('REFERENCES',style='Heading 1')
for line in REFS.read_text(encoding='utf-8').splitlines():
    s=line.strip()
    if not s or s.startswith('#'):continue
    p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.LEFT;p.paragraph_format.left_indent=Inches(.28);p.paragraph_format.first_line_indent=Inches(-.28);p.paragraph_format.space_after=Pt(5)
    r=p.add_run(clean_inline(s));r.font.name='Times New Roman';r.font.size=Pt(10.5)

OUT.parent.mkdir(parents=True,exist_ok=True);doc.save(OUT)

# Remove unreferenced figures from the sample report so old project media do not travel with this report.
tmp=OUT.with_suffix('.scrubbed.docx')
with zipfile.ZipFile(OUT,'r') as zin,zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as zout:
    rel_name='word/_rels/document.xml.rels'
    document_root=etree.fromstring(zin.read('word/document.xml'))
    used_rids=set(document_root.xpath('//@r:embed | //@r:id',namespaces={'r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}))
    removed_media=set()
    rels_root=etree.fromstring(zin.read(rel_name))
    for rel in rels_root:
        if rel.get('Type','').endswith('/image') and rel.get('Id') not in used_rids:
            removed_media.add(os.path.normpath(os.path.join('word',rel.get('Target',''))).replace('\\','/'))
    for info in zin.infolist():
        name=info.filename
        data=zin.read(name)
        if name==rel_name:
            root=etree.fromstring(data)
            for rel in list(root):
                if rel.get('Type','').endswith('/image') and rel.get('Id') not in used_rids:
                    root.remove(rel)
            data=etree.tostring(root,xml_declaration=True,encoding='UTF-8',standalone=True)
        if name in removed_media:continue
        zout.writestr(info,data)
os.replace(tmp,OUT)

check=Document(OUT)
full='\n'.join(p.text for p in check.paragraphs)+'\n'+'\n'.join(c.text for t in check.tables for row in t.rows for c in row.cells)
words=re.findall(r"\b[\w’'-]+\b",full)
print('WROTE',OUT)
print('PARAGRAPHS',len(check.paragraphs),'TABLES',len(check.tables),'FIGURES',len(check.inline_shapes),'WORDS',len(words))
print('BYTES',OUT.stat().st_size)
