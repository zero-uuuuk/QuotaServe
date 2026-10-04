"""Rebuild Figure 5 as an editable, self-contained SVG from the PNG reference.

Run with the research repository's .venv/bin/python. The PNG remains unchanged.
Fonts are subsetted from the local macOS Arial Narrow and Times New Roman fonts.
"""
from base64 import b64encode
from html import escape
from io import BytesIO
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'figures/005_quotaserve_overview.svg'
FONT_DIR = Path('/System/Library/Fonts/Supplemental')
parts = []


def rect(id, x, y, w, h, fill='white', stroke='#151515', width=1.8, extra=''):
    parts.append(f'<rect id="{id}" x="{x}" y="{y}" width="{w}" height="{h}" '
                 f'fill="{fill}" stroke="{stroke}" stroke-width="{width}" {extra}/>')


def text(id, x, y, value, size=24, anchor='middle', cls='', raw=False):
    parts.append(f'<text id="{id}" x="{x}" y="{y}" font-size="{size}" '
                 f'text-anchor="{anchor}" class="{cls}">{value if raw else escape(value)}</text>')


def math(value, sub=None, upright=False):
    content = escape(value)
    if sub is not None:
        content += f'<tspan baseline-shift="sub" font-size="70%">{escape(sub)}</tspan>'
    return f'<tspan class="math{" upright" if upright else ""}">{content}</tspan>'


def path(id, d, bidirectional=False, arrow=True, width=2):
    markers = ' marker-end="url(#arrow)"' if arrow else ''
    if bidirectional:
        markers += ' marker-start="url(#arrow)"'
    parts.append(f'<path id="{id}" d="{d}" fill="none" stroke="#101010" '
                 f'stroke-width="{width}" stroke-linejoin="miter"{markers}/>')


def row(id, x, y, w, h, content, size=24):
    rect(id+'-box', x,y,w,h)
    text(id+'-text',x+w/2,y+h/2+size*.33,content,size,raw=True)


parts.append('<g id="applications" aria-label="Applications send identified requests">')
for name,x,label,fill in [('chat',226,'Application A (Chat)','blue'),
                          ('agent',543,'Application B (Agent)','green'),
                          ('other',860,'Application C','purple')]:
    rect('application-'+name,x,14,285,54,'url(#'+fill+')',width=2)
    text('application-'+name+'-label',x+142.5,50,label,30,cls='heading')
path('application-bus','M 368 68 V 103 H 1003 V 68',arrow=False)
path('requests-to-api','M 685 68 V 128 H 368 V 195')
text('request-identifiers',879,133,'Requests + application_id + session_id',24)
parts.append('</g>')

parts.append('<g id="serving-instance">')
rect('instance-boundary',28,141,1480,864,'none',width=1.7,extra='stroke-dasharray="9 6" rx="5"')
text('instance-title',47,179,'LLM Serving Instance',34,'start','heading')
for name,x,w,label in [('api',50,357,'API Server'),('scheduler',591,352,'Scheduler'),
                       ('executor',1162,324,'Model Executor')]:
    rect(name,x,195,w,74,'url(#gray)',width=2)
    text(name+'-label',x+w/2,245,label,32,cls='heading')
path('api-to-scheduler','M 407 233 H 591')
path('scheduler-to-executor','M 943 233 H 1162')
text('execute',1050,223,'Execute',24)
path('scheduler-to-tracker','M 675 269 V 325 H 243 V 362')
text('request-events',456,298,'Request events',24)
text('kv-usage',456,319,'and KV usage',24)
path('scheduler-to-eviction','M 863 269 V 325 H 1139 V 362')
text('allocation-request',1040,312,'Allocation request: app '+math('a'),24,raw=True)

parts.append('<g id="demand-tracker" aria-label="Demand Tracker">')
rect('tracker-panel',60,362,382,314,'url(#blue)',width=2.3)
text('tracker-heading',251,400,'Demand Tracker',32,cls='heading')
row('track-sessions',75,418,352,48,'Track queued, running, idle sessions')
row('latest-footprint',75,480,352,48,'Latest session footprint: '+math('d','s'))
row('ewma',75,543,352,45,'EWMA: footprint '+math('D','i')+', think time '+math('G','i'))
row('idle-expiry',75,605,352,49,'Expire idle sessions after '+math('T','i'))
parts.append('</g>')

parts.append('<g id="quota-allocator" aria-label="Quota Allocator">')
rect('quota-panel',508,362,382,314,'url(#green)',width=2.3)
text('quota-heading',699,400,'Quota Allocator',32,cls='heading')
row('session-demand',529,418,345,48,'Aggregate session demand: '+math('w','i'))
row('total-demand',529,479,345,47,'Total block demand: '+math('W'))
equation=(math('q̂','i')+math(' = ',upright=True)+math('w','i')+
          math(' · min(1, ',upright=True)+math('B')+math('/',upright=True)+math('W')+math(')',upright=True))
rect('quota-equation-box',529,539,345,49)
text('quota-equation-text',701.5,570,equation,28,raw=True)
row('round-quotas',529,607,345,48,'Round to block quotas: '+math('q','i'))
parts.append('</g>')

parts.append('<g id="eviction-controller" aria-label="Eviction Controller, four priorities">')
rect('eviction-panel',948,362,417,314,'url(#orange)',width=2.3)
text('eviction-heading',1156.5,400,'Eviction Controller',32,cls='heading')
row('priority-1',963,412,387,36,'1. Uncached free block')
row('priority-2',963,456,387,39,'2. Expired-session cache: LRU')
rect('priority-3-box',963,504,387,65)
eligibility=('3. Eligible apps: '+math('n','i')+math(' + ',upright=True)+
             '<tspan class="indicator">1</tspan>'+math('[',upright=True)+math('i')+
             math(' = ',upright=True)+math('a')+math('] > ',upright=True)+math('q','i'))
text('priority-3-condition',1156.5,532,eligibility,25,raw=True)
text('priority-3-order',1156.5,559,'Oldest LRU block among eligible apps',24)
row('priority-4',963,578,387,40,'4. If no eligible block: global LRU')
text('eviction-condition',1156.5,654,'Only unreferenced cached blocks are evictable',22)
parts.append('</g>')

path('tracker-to-quota','M 442 530 H 508')
text('session-demand-label-1',475,497,'Session',21)
text('session-demand-label-2',475,519,'demand',21)
path('quota-to-eviction','M 890 519 H 948')
text('quota-label',918,500,math('q','i'),29,raw=True)
path('tracker-to-accounting','M 251 676 V 762')
text('mapping-label',265,719,'Session–block mapping',24,'start')
text('expiration-label',265,741,'and expiration',24,'start')
path('accounting-to-eviction','M 1064 762 V 676')
text('occupancy-label',938,719,'Occupancy + candidates',24)
text('candidates-label',938,743,math('(',upright=True)+math('n','i')+math(', ',upright=True)+
     math('F','i')+math(', ',upright=True)+math('Z')+math(')',upright=True),26,raw=True)
path('eviction-to-accounting','M 1195 676 V 762')
text('selected-block-label',1210,736,'Selected block',24,'start')

parts.append('<g id="shared-kv-cache" aria-label="Shared KV Cache and Block Accounting">')
rect('cache-panel',60,762,1284,193,'url(#gray)',width=2)
text('cache-heading',85,803,'Shared KV Cache and Block Accounting',34,'start','heading')
path('accounting-divider','M 938 786 V 938',arrow=False,width=1.5)
blocks=[(88,'blue'),(130,'blue'),(172,'green'),(214,'green'),(256,'hatch-blue'),
        (298,'purple'),(340,'hatch-purple'),(382,'white'),(424,'white'),(466,'white'),
        (562,'blue'),(604,'white'),(646,'green'),(688,'hatch-green'),(730,'white'),
        (772,'hatch-purple'),(814,'purple'),(856,'white')]
for i,(x,color) in enumerate(blocks):
    rect('kv-block-'+str(i+1),x,828,35,42,'white' if color=='white' else 'url(#'+color+')')
text('omitted-blocks',529,859,'⋯',41,cls='math upright')
rect('legend-active',88,898,36,39,'url(#blue)')
text('legend-active-text',137,929,'Solid: in use',24,'start')
rect('legend-cached',289,898,37,39,'url(#hatch-blue)')
text('legend-cached-text',340,929,'Hatched: cached / evictable',24,'start')
rect('legend-free',607,898,37,39)
text('legend-free-text',660,929,'Blank: free',24,'start')
for id,y,value in [('resident',804,math('n','i')+': resident blocks'),
                   ('evictable',834,math('F','i')+': evictable cached blocks'),
                   ('expired',863,math('Z')+': expired-session candidates'),
                   ('references',891,'Session-block references'),
                   ('queues',918,'Per-application LRU queues'),
                   ('capacity',945,math('B')+': total KV blocks')]:
    text('accounting-'+id,978,y,value,23,'start',raw=True)
parts.append('</g>')

path('executor-kv-read-write','M 1402 269 V 983 H 634 V 955',bidirectional=True,width=2.8)
# A white label background matches the raster reference; the connector is one path.
rect('kv-label-background',1358,797,140,35,'white','none',0)
text('read-write-kv',1428,824,'Read / write KV',24)
parts.append('</g>')

# Embed small editable font subsets so another computer does not need these fonts.
body='\n'.join(parts)
chars=''.join(chr(i) for i in range(32,127))+'–⋯̂'
font_css=[]
for family,file,weight,style in [
    ('QS Narrow','Arial Narrow.ttf','400','normal'),
    ('QS Narrow','Arial Narrow Bold.ttf','700','normal'),
    ('QS Math','Times New Roman.ttf','400','normal'),
    ('QS Math','Times New Roman Italic.ttf','400','italic')]:
    font=TTFont(FONT_DIR/file)
    options=subset.Options()
    options.flavor='woff'
    options.recalc_timestamp=False
    sub=subset.Subsetter(options=options)
    sub.populate(text=chars)
    sub.subset(font)
    font.flavor='woff'
    buf=BytesIO();font.save(buf)
    encoded=b64encode(buf.getvalue()).decode('ascii')
    font_css.append(f'@font-face {{font-family:"{family}";font-style:{style};font-weight:{weight};'
                    f'src:url(data:font/woff;base64,{encoded}) format("woff");}}')

defs=['<defs>','<style>'+''.join(font_css)+'''
text {font-family:"QS Narrow","Arial Narrow",Arial,sans-serif; fill:#080810;}
.heading {font-weight:700;}
.math {font-family:"QS Math","Times New Roman",serif;font-style:italic;}
.upright {font-style:normal;}
.indicator {font-family:"QS Math","Times New Roman",serif;font-style:normal;font-weight:700;}
</style>''',
'<marker id="arrow" viewBox="0 0 8 8" refX="7.7" refY="4" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M0 0 L8 4 L0 8 Z" fill="#101010"/></marker>']
for name,left,right in [('blue','#cceafa','#c0e4f7'),('green','#cdf1c7','#b8efb5'),
                        ('orange','#fbd7b6','#facba5'),('purple','#e0cdf4','#d5b9ee'),
                        ('gray','#f0f0f0','#eaeaea')]:
    defs.append(f'<linearGradient id="{name}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{left}"/><stop offset="1" stop-color="{right}"/></linearGradient>')
for name,color in [('blue','#00a8e8'),('green','#24c547'),('purple','#b44deb')]:
    defs.append(f'<pattern id="hatch-{name}" width="8" height="8" patternUnits="userSpaceOnUse"><rect width="8" height="8" fill="white"/><path d="M-2 2 L2 -2 M0 8 L8 0 M6 10 L10 6" stroke="{color}" stroke-width="2.5"/></pattern>')
defs.append('</defs>')
svg='''<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="1536" height="1024" viewBox="0 0 1536 1024" role="img" aria-labelledby="title description">
<title id="title">QuotaServe overview</title>
<desc id="description">Editable vector reconstruction of Figure 5. Session demand tracking, quota allocation and four-stage cache eviction within a shared LLM serving instance. All diagram objects are vector elements; fonts are embedded subsets.</desc>
'''+ '\n'.join(defs)+'\n<rect width="1536" height="1024" fill="white"/>\n'+body+'\n</svg>\n'
OUT.write_text(svg)
print(f'Wrote {OUT} ({len(svg):,} bytes); no raster image embedded.')
