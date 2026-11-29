"""Installer note accompanying the separately verified native frame run."""
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph


def write_note(path,result):
    c=Canvas(str(path),pagesize=A4,invariant=1)
    w,h=A4; left=18*mm; body=w-2*left
    ink=HexColor('#153343'); teal=HexColor('#236476'); grey=HexColor('#537080'); pale=HexColor('#e9f1f3')
    c.setTitle('HR5 Bengaluru rooftop PV retrofit | Installer note')
    c.setAuthor('Steltic India design package')
    old=result['as_built'];new=result['retrofit'];cov=new['covered'];fix=new['support']
    def header(title,num):
        c.setFillColor(ink);c.rect(0,h-33*mm,w,33*mm,fill=1,stroke=0)
        c.setFillColor(HexColor('#c4dade'));c.setFont('Helvetica-Bold',9)
        c.drawString(left,h-10*mm,'STELTIC  /  INDIA      BENGALURU   IN_Ex5')
        c.setFillColor(HexColor('#ffffff'));c.setFont('Helvetica-Bold',21)
        c.drawString(left,h-23*mm,title)
        c.setFillColor(grey);c.setFont('Helvetica',8)
        c.drawString(left,10*mm,'PV installer and steelwork contractor  |  Design coordination issue')
        c.drawRightString(w-left,10*mm,f'{num} / 2')
    def text(content,y,size=10,width=body,x=left):
        st=ParagraphStyle('body',fontName='Helvetica',fontSize=size,leading=size*1.32,textColor=ink)
        p=Paragraph(content,st);_,th=p.wrap(width,500*mm);p.drawOn(c,x,y-th);return y-th-3.1*mm
    def heading(label,y):
        c.setFillColor(teal);c.setFont('Helvetica-Bold',12);c.drawString(left,y-11,label);return y-17
    def span_sketch(y):
        y=heading('One fully covered bay',y)
        x0=left+6*mm; length=body-12*mm; base=y-21*mm
        c.setStrokeColor(teal);c.setFillColor(ink);c.setLineWidth(2)
        c.line(x0,base,x0+length,base)
        for fraction in (0,1):
            x=x0+fraction*length;c.setLineWidth(1)
            c.line(x,base,x-3*mm,base-5*mm);c.line(x,base,x+3*mm,base-5*mm)
            c.line(x-3*mm,base-5*mm,x+3*mm,base-5*mm)
        c.setFont('Helvetica',8)
        for i in (1,3,5,7):
            x=x0+length*i/8;c.setStrokeColor(teal);c.line(x,base+2*mm,x,base+9*mm)
            c.line(x,base+2*mm,x-1.3*mm,base+4.5*mm);c.line(x,base+2*mm,x+1.3*mm,base+4.5*mm)
            c.drawCentredString(x,base+11*mm,f'{7.5*i/8:.4f} m')
        for i in (1,2):
            x=x0+length*i/3;c.setStrokeColor(grey);c.line(x,base-3*mm,x,base+1*mm)
            c.drawCentredString(x,base-7*mm,f'Bridge {7.5*i/3:.1f} m')
        c.drawCentredString(x0+length/2,base-13*mm,'Purlin span 7.5 m between rafters. Arrows show the four rail reaction stations.')
    def end_sketch(y):
        y=heading('Set-out at a single end',y)
        x0=left+19*mm; z=y-43*mm; s=.20*mm
        def X(v):return x0+v*s
        def Z(v):return z+v*s
        c.setStrokeColor(grey);c.setFillColor(pale)
        c.rect(X(-52),Z(-12),136*s,12*s,fill=1,stroke=1)
        c.rect(X(-5),Z(-88),10*s,76*s,fill=1,stroke=1)
        path=c.beginPath();path.moveTo(X(11),Z(-12));path.lineTo(X(66),Z(-12));path.lineTo(X(66),Z(-24));path.lineTo(X(15),Z(-77));path.lineTo(X(5),Z(-77));path.lineTo(X(5),Z(-28));path.close()
        c.drawPath(path,fill=1,stroke=1)
        c.setStrokeColor(teal);c.setFillColor(pale);c.rect(X(2),Z(0),60*s,168*s,fill=1,stroke=1)
        c.setDash(3,2);c.line(X(-12),Z(23),X(84),Z(23));c.setDash()
        for dy in (55,115):
            c.setFillColor(teal);c.circle(X(32),Z(23+dy),4,fill=0,stroke=1)
        c.setFillColor(ink);c.setFont('Helvetica',8)
        label_x=left+78*mm
        for dy,label in ((138,'Upper bolt 115 mm above soffit'),(78,'Lower bolt 55 mm above soffit'),(23,'Dashed line marks the purlin soffit'),(-7,'Rafter flange and site-welded fin foot'),(-48,'Stiffener below the rafter top flange')):
            start=X(63) if dy>=0 else X(67);c.setStrokeColor(grey)
            c.line(start,Z(dy),label_x-2*mm,Z(dy));c.drawString(label_x,Z(dy)-2,label)
        c.drawString(left,Z(-103),'Side elevation, schematic. The surveyed taper sets the fin height below the purlin soffit.')
    header('Rooftop PV replacement schedule',1)
    y=h-42*mm
    y=text('Replace all 180 main roof purlins before adding the 1,687.5 m² array. This issue provides the steel replacement and end connection for coordination. The engineer of record releases installation after the field and supplier checks on page 2.',y,11)
    y=heading('The three design stages',y-1*mm)
    head=['Configuration','Purlin section','Maximum D/C']; widths=[68*mm,68*mm,37*mm]
    data=[head,['Original roof, no PV','LZ280 x 75 x 20 x 2.55',f"{old['zero_pv_max_purlin_dc']:.3f}"],
          ['Original roof, proposed PV','LZ280 x 75 x 20 x 2.55',f"{old['max_purlin_dc']:.3f}"],
          ['Replacement, proposed PV','Z280 x 75 x 25 x 3.0 GP350',f"{new['max_purlin_dc']:.3f}"]]
    for i,row in enumerate(data):
        height=8*mm
        if i%2==0:c.setFillColor(pale);c.rect(left,y-height,body,height,stroke=0,fill=1)
        c.setFillColor(ink);c.setFont('Helvetica-Bold' if i in (0,3) else 'Helvetica',9.2)
        for k,v in enumerate(row):c.drawString(left+sum(widths[:k])+3*mm,y-5.2*mm,v)
        y-=height
    y-=4*mm
    y=text(f"The original calculation found {old['failing_purlins']} overloaded purlins. Its uniform-PV sweep passed at {old['last_passing_kNm2']:.2f} kN/m² and first failed at {old['first_failing_kNm2']:.2f} kN/m² using 100 mm end bearing. At the actual shared 70 mm bearing, the original section reaches {old['as_modelled_70mm_with_pv_dc']:.3f} under the specified array.",y,9.6)
    y=heading('Replacement steel and loading',y)
    y=text('Roll-form equal-flange Z sections 280 mm deep by 75 mm wide with 25 mm lips, 3.0 mm base metal and 4.5 mm inside bend radii. Require IS 277 GP350 coil with Z275 coating, certified yield strength at least 350 MPa and tensile strength at least 420 MPa. Verify IS 801 clause 2.2 material suitability.',y)
    y=text('Retain the 7.5 m bays and 1.5 m purlin spacing. Keep the four PV fields, the 1 m central access route and the eave/ridge clearances on the coordinated drawings. The design applies 0.15 kN/m² on 160 covered purlins and 0.1125 kN/m² PV load on the primary frame. Twenty further purlins are replaced outside the array tributaries.',y)
    y=text(f"The governing replacement check is end web crippling on 70 mm of bearing. Gravity deflection is {cov['gravity_deflection_mm']:.1f} mm against 50 mm. Calculated added steel and fittings weigh {new['added_weight_kN']:.1f} kN. The primary model carries {new['applied_weight_kN']:.1f} kN additional permanent load in gravity and seismic weight.",y)
    y=text(f"Native primary-frame checks completed. Maximum member D/C is {new['native_member_max_dc']:.3f} and maximum connection D/C is {new['native_connection_max_dc']:.3f}. The three-stage reactions CSV gives all six components at each support.",y,9.6)
    if y<64*mm:raise ValueError(f'Installer page 1 exceeds the text area: {y/mm:.1f} mm')
    span_sketch(y-2*mm)
    c.showPage();header('Purlin end attachment and site checks',2)
    y=h-41*mm
    y=heading('Fit the same end detail at all 360 purlin ends',y)
    y=text('Provide a tapered heel-bearing pack with at least 70 mm bearing per end. Extend the existing 40 mm packing to support the Z heel up to the opposite web face. Fit one 25 mm E250 B0 fin 60 mm wide along the bay, 2 mm clear of the grid line. Its top is 145 mm above the purlin soffit. Put the fin on the side opposite the lower Z outstand.',y)
    y=text('Install two M16 class 4.6 bearing bolts per end in 18 mm holes. Center the bolts 32 mm from the grid at 55 and 115 mm above the soffit. Put a 40 x 40 x 4 mm square washer against the sheet at each bolt. Fit the nuts, preserve tool clearance and repair the zinc coating.',y)
    y=text('Align a 10 mm E250 B0 transverse stiffener below each fin on the rafter. Cut to 90 mm from the web centreline and 110 mm deep, with 16 mm relief for the existing flange-to-web weld. Seat the stiffener against the web and the underside of the top flange.',y)
    y=text('Use E41 or equivalent compatible weld metal. Provide continuous 6 mm site fillets on both sides of the fin foot (60 mm actual length), both sides of the stiffener-to-flange edge (at least 60 mm actual) and both sides of the stiffener-to-web edge (at least 88 mm actual). Secure the widened pack to the rafter with two 60 mm long 6 mm fillets per purlin end. Dress the fit to the measured taper. Require fit-up root gap under 2 mm. Verify WPS, weld access and inspect before recladding.',y)
    y=text(f"End reaction per covered purlin is {fix['gravity_kN']:.2f} kN downward or {fix['uplift_kN']:.2f} kN upward. The governing site-fin weld D/C is {fix['max_dc']:.3f}. This local check covers net outward pressure up to {cov['local_net_uplift_kPa']:.2f} kN/m² with no stabilising dead-load credit.",y)
    y=heading('Release checks before installation',y-1*mm)
    y=text(f"Verify the surveyed section properties, rafter flange thickness of at least 25 mm, web thickness of at least 12 mm, pack height up to 260 mm and sound parent metal. Appoint the erection engineer to specify temporary bracing, staged removal and fall protection.",y,9.7)
    y=text(f"Provide positive sheet restraint and torsional bridging to both flanges at both third points, 2.5 m and 5.0 m into each bay. The supplier must substantiate these restraints, retained fly-brace connections and all sheet and PV fixings. The calculation uses four equal gravity rail reactions of up to {cov['rail_pv_service_vertical_kN']:.3f} kN per purlin bay at the eighth-points with at least 50 mm bearing. Each rail station is limited to {cov['rail_service_net_uplift_kN']:.3f} kN net outward load. Submit actual reactions, wind zones, eccentricity and torsion for verification.",y,9.7)
    y=text('The foundation engineer must check existing anchors, concrete breakout, pedestal and soil against the reaction envelope. Submit the steel certificates, connection inspection records and supplier checks to the engineer of record for release.',y,9.7)
    if y<86*mm:raise ValueError(f'Installer page 2 exceeds the text area: {y/mm:.1f} mm')
    end_sketch(y-2*mm)
    c.showPage();c.save()
