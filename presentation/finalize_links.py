"""Add the real project URLs and QR codes to clean copies of both posters.

Install the publishing helpers with: python -m pip install reportlab pypdf Pillow
Run from any folder:
  python finalize_links.py --github "https://github.com/OWNER/REPO" --colab "COLAB_URL"

Supply the published project links after checking access in a signed-out
browser. This utility validates their form but does not check permissions.
It writes Digital_Poster_Linked.pdf and .pptx alongside the source posters.
"""
import argparse
import copy
from io import BytesIO
from pathlib import Path
import posixpath
import re
from urllib.parse import urlparse
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Link
from reportlab.graphics.barcode.qrencoder import QRCode, QRErrorCorrectLevel
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parent
NS = {'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
      'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
      'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
      'rel': 'http://schemas.openxmlformats.org/package/2006/relationships'}
for prefix, uri in NS.items():
    ET.register_namespace(prefix, uri)
q = lambda prefix, local: '{'+NS[prefix]+'}'+local
SCALE, HEIGHT = 1.44, 1200
SLOTS = {
    'colab': {'x': 1637, 'y': 29, 'size': 112, 'tx': 1449, 'ty': 91, 'label': 'colab-status'},
    'github': {'x': 1641, 'y': 1080, 'size': 108, 'tx': 1180, 'ty': 1143, 'label': 'repo-status'},
}


def verified_form(value, service):
    u = urlparse(value)
    host = 'github.com' if service == 'github' else 'colab.research.google.com'
    if u.scheme != 'https' or u.netloc != host or not u.path.strip('/'):
        raise ValueError(f'Please supply an HTTPS {host} project URL.')
    if service == 'github':
        if not re.fullmatch(r'/[\w.-]+/[\w.-]+/?',u.path):
            raise ValueError('The GitHub URL must identify the repository root.')
        return f'https://{host}'+u.path.rstrip('/')
    if not re.match(r'^/(drive/[^/]+|github/[^/]+/[^/]+/blob/.+\.ipynb)$',u.path):
        raise ValueError('The Colab URL must open a Drive notebook or a specific GitHub notebook.')
    return value


def qr_png(url):
    qr = QRCode(None, QRErrorCorrectLevel.M)
    qr.addData(url); qr.make()
    n=qr.getModuleCount()
    unit=max(8, int(700/(n+8)))
    png=Image.new('RGB',((n+8)*unit,(n+8)*unit),'white')
    draw=ImageDraw.Draw(png)
    for row in range(n):
        for col in range(n):
            if qr.isDark(row,col):
                x,y=(col+4)*unit,(row+4)*unit
                draw.rectangle((x,y,x+unit-1,y+unit-1),fill='black')
    stream=BytesIO();png.save(stream,format='PNG');return stream.getvalue()


def link_lines(k, url):
    if k=='colab':
        return ['Open notebook']
    if stringWidth(url,'Helvetica',15) < 430:
        return [url]
    # Print the complete URL over at most three lines.
    lines=['']
    for char in url:
        if stringWidth(lines[-1]+char,'Helvetica',15) > 424:
            lines.append('')
        lines[-1] += char
    return lines


def linked_pdf(urls, codes, destination):
    source=PdfReader(ROOT/'Digital_Poster.pdf')
    page=source.pages[0]
    # Remove the provisional labels from the page content, including
    # searchable text, before adding the final links and opaque QR images.
    contents=page.get_contents()
    for operands, op in contents.operations:
        if op==b'Tj' and str(operands[0]) in ('Link pending','Repository link pending'):
            from pypdf.generic import TextStringObject
            operands[0]=TextStringObject('')
    contents.operations=contents.operations
    page.replace_contents(contents)
    buffer=BytesIO()
    c=Canvas(buffer,pagesize=(1800*SCALE,HEIGHT*SCALE));c.scale(SCALE,SCALE)
    rects=[]
    for key, a in SLOTS.items():
        x,y,size=a['x'],a['y'],a['size']
        c.drawImage(ImageReader(BytesIO(codes[key])),x,HEIGHT-y-size,size,size)
        tx,ty=a['tx'],a['ty']
        lines=link_lines(key,urls[key])
        fs=15 if key=='github' else 17
        if len(lines)>2: ty-=7
        c.setFillColor(HexColor('#D5EBE3'));c.setFont('Helvetica',fs)
        for i,l in enumerate(lines):
            c.drawString(tx,HEIGHT-ty-fs*.88-i*16,l)
        link_w=max(stringWidth(l,'Helvetica',fs) for l in lines)
        rects.append(((tx,HEIGHT-ty-len(lines)*16,tx+link_w,HEIGHT-ty+2),urls[key]))
        rects.append(((x,HEIGHT-y-size,x+size,HEIGHT-y),urls[key]))
    c.showPage();c.save()
    page.merge_page(PdfReader(BytesIO(buffer.getvalue())).pages[0])
    writer=PdfWriter();writer.add_page(page)
    for coords,url in rects:
        writer.add_annotation(0,Link(rect=tuple(i*SCALE for i in coords),url=url))
    writer.add_metadata({'/Title':'A month of magnitude 4+ earthquakes',
                         '/Author':'Shenyuan Li, Tingxuan Nan, Bonian Jin'})
    writer.write(destination)


def linked_pptx(urls, codes, destination):
    slidepath='ppt/slides/slide1.xml'; relpath='ppt/slides/_rels/slide1.xml.rels'
    with ZipFile(ROOT/'Digital_Poster.pptx') as inp:
        slide=ET.fromstring(inp.read(slidepath));rels=ET.fromstring(inp.read(relpath))
        replacements={}
        for key,a in SLOTS.items():
            r_id='rIdPoster'+key
            ET.SubElement(rels,q('rel','Relationship'), {'Id':r_id,
                'Type':NS['r']+'/hyperlink','Target':urls[key],'TargetMode':'External'})
            # Identify the unique slide photo by its exact known design position.
            picture=None
            for pic in slide.findall('.//p:pic',NS):
                off=pic.find('p:spPr/a:xfrm/a:off',NS)
                if off is not None and abs(int(off.get('x'))/18288-a['x'])<1 and abs(int(off.get('y'))/18288-a['y'])<1:
                    picture=pic;break
            if picture is None: raise ValueError('The source poster layout has changed.')
            embed=picture.find('p:blipFill/a:blip',NS).get(q('r','embed'))
            rel=next(r for r in rels if r.get('Id')==embed)
            path=posixpath.normpath(posixpath.join('ppt/slides',rel.get('Target'))).lstrip('/')
            # Each placeholder can reference the same media file; create a separate
            # image relationship for each QR so the two destinations stay distinct.
            path='ppt/media/project-'+key+'-qr.png'
            img_id='rIdPosterQR'+key
            ET.SubElement(rels,q('rel','Relationship'),{'Id':img_id,'Type':NS['r']+'/image','Target':'../media/project-'+key+'-qr.png'})
            picture.find('p:blipFill/a:blip',NS).set(q('r','embed'),img_id)
            replacements[path]=codes[key]
            ET.SubElement(picture.find('p:nvPicPr/p:cNvPr',NS),q('a','hlinkClick'),{q('r','id'):r_id})
            shape=next(s for s in slide.findall('.//p:sp',NS) if s.find('p:nvSpPr/p:cNvPr',NS).get('name')==a['label'])
            para=shape.find('p:txBody/a:p',NS)
            run=para.find('a:r',NS)
            run.find('a:t',NS).text=urls[key] if key=='github' else 'Open notebook'
            rp=run.find('a:rPr',NS)
            if rp is None: rp=ET.SubElement(run,q('a','rPr'))
            ET.SubElement(rp,q('a','hlinkClick'),{q('r','id'):r_id})
            if key=='github':
                lines=link_lines(key,urls[key]);run.find('a:t',NS).text=lines[0]
                rp.set('sz','2160')
                body=shape.find('p:txBody',NS)
                for line in lines[1:]:
                    p2=copy.deepcopy(para);p2.find('a:r/a:t',NS).text=line;body.append(p2)
                ext=shape.find('p:spPr/a:xfrm/a:ext',NS)
                ext.set('cy',str(round((len(lines)*22+4)*18288)))
                if len(lines)>1:
                    off=shape.find('p:spPr/a:xfrm/a:off',NS)
                    off.set('y',str(round((a['ty']-8)*18288)))
        replacements[slidepath]=ET.tostring(slide,encoding='utf-8',xml_declaration=True)
        replacements[relpath]=ET.tostring(rels,encoding='utf-8',xml_declaration=True)
        with ZipFile(destination,'w') as out:
            for item in inp.infolist():
                out.writestr(item,replacements.pop(item.filename,inp.read(item.filename)))
            for name,data in replacements.items(): out.writestr(name,data)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--github',required=True);parser.add_argument('--colab',required=True)
    args=parser.parse_args()
    urls={k:verified_form(getattr(args,k),k) for k in SLOTS}
    codes={k:qr_png(v) for k,v in urls.items()}
    pdf=ROOT/'Digital_Poster_Linked.pdf';pptx=ROOT/'Digital_Poster_Linked.pptx'
    linked_pdf(urls,codes,pdf);linked_pptx(urls,codes,pptx)
    print(pdf);print(pptx)
