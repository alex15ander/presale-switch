import csv,io,json,zipfile,subprocess,datetime,sys
from pathlib import Path
from collections import defaultdict
root=Path('/tmp/psdata')
root.mkdir(exist_ok=True)
cities=dict(zip('abcdefghijkmnopqtuvwxz','臺北市 臺中市 基隆市 臺南市 高雄市 新北市 宜蘭縣 桃園市 嘉義市 新竹縣 苗栗縣 南投縣 彰化縣 新竹市 雲林縣 嘉義縣 屏東縣 花蓮縣 臺東縣 金門縣 澎湖縣 連江縣'.split()))
def download(s):
    f=root/(s+'.zip')
    if 'cached' not in sys.argv or not zipfile.is_zipfile(f):
        url='https://plvr.land.moi.gov.tw/Download'+('?' if s=='current' else 'Season?season='+s+'&')+'type=zip&fileName=lvr_landcsv.zip'
        subprocess.run(['curl','-fsSL','--retry','3','--max-time','150',url,'-o',str(f)],check=True)
    return f
def rows(f):
    with zipfile.ZipFile(f) as z:
        names=[n for n in z.namelist() if n.lower().endswith('_lvr_land_b.csv')]
        assert len(names)>=10
        for n in names:
            with z.open(n) as src:
                reader=csv.DictReader((line.replace(chr(0),'').replace(chr(34),'') if line.count(chr(34))%2 else line.replace(chr(0),'')) for line in io.TextIOWrapper(src,encoding='utf-8-sig'))
                assert '建案名稱' in reader.fieldnames
                next(reader,None)
                for r in reader:
                    date=r['交易年月日'].strip()
                    name=(r['建案名稱'] or '').strip()
                    code=(r['編號'] or '').strip()
                    if not code or not name and not r.get('解約情形'):continue
                    if (r.get('解約情形') or '').strip():
                        yield code,None
                        continue
                    if not name or not date.isdigit() or len(date)!=7 or not r['單價元平方公尺']: continue
                    price=float(r['單價元平方公尺'])
                    if price>0 and 1<=int(date[3:5])<=12:
                        yield code,[cities[n[0].lower()],r['鄉鎮市區'].strip(),name,date,price]
current=download('current')
stamp=datetime.date(*zipfile.ZipFile(current).getinfo('a_lvr_land_b.csv').date_time[:3])
recent=Path('recent.json')
old=json.loads(recent.read_text()) if recent.exists() else {}
if old.get('stamp')==str(stamp) and Path('prices.json').exists():sys.exit()
if old.get('stamp','')>str(stamp):raise ValueError('stale source')
allrows={}
seasons=[]
for y in range(110,stamp.year-1910):
    for q in range(1,5):
        if (y+1911,q)>(stamp.year,(stamp.month+2)//3):break
        s=f'{y}S{q}'
        if s<'110S3':continue
        f=download(s)
        if not zipfile.is_zipfile(f):
            if s==f'{stamp.year-1911}S{(stamp.month+2)//3}' and s not in old.get('seasons',[]):continue
            raise ValueError(s)
        allrows.update(rows(f))
        seasons.append(s)
        print(s,len(allrows),flush=True)
recentrows=old.get('rows',{})
latest=dict(rows(current))
assert len(latest)>50 and len(allrows)>50000
recentrows.update(latest)
recentrows={k:v for k,v in recentrows.items() if k not in allrows or k in latest or v is None}
allrows.update(recentrows)
data={}
count=0
for row in allrows.values():
    if not row:continue
    c,d,n,date,price=row
    if date<'1100701':continue
    quarter=date[:3]+'Q'+str((int(date[3:5])+2)//3)
    bucket=data.setdefault(c,{}).setdefault(d,{}).setdefault(n,{}).setdefault(quarter,[0,0])
    bucket[0]+=price
    bucket[1]+=1
    count+=1
for city in data.values():
    for district in city.values():
        for project in district.values():
            for b in project.values():b[0]=round(b[0]/b[1]/3025,2)
def write(path,obj):Path(path).write_text(json.dumps(obj,ensure_ascii=False,separators=(',',':'),sort_keys=True))
write(recent,dict(stamp=str(stamp),rows=recentrows,seasons=seasons))
write('prices.json',dict(date=str(stamp),last=seasons[-1],count=count,data=data))
print(stamp,count,len(data))
