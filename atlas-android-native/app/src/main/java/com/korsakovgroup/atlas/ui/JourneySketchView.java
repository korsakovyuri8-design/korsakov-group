package com.korsakovgroup.atlas.ui;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.RectF;
import android.view.View;
import java.util.ArrayList;
import java.util.List;

/** Native schematic trip view, deliberately not a geographic map or live navigation. */
public final class JourneySketchView extends View {
    private final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
    private final List<String> stops=new ArrayList<>();
    private final int navy, warm, muted, halo;
    public JourneySketchView(Context context, List<String> values) {
        this(context, values, Color.rgb(14,47,59), Color.rgb(247,244,236), Color.rgb(103,112,113), Color.WHITE);
    }
    /** Colours follow the screen's palette: ink for stops and names, a panel behind, muted numbers. */
    public JourneySketchView(Context context, List<String> values, int ink, int panel, int quiet, int ring) {
        super(context);
        navy=ink; warm=panel; muted=quiet; halo=ring;
        stops.addAll(values);
        setContentDescription("Journey overview, schematic only, not to scale");
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_YES);
    }
    @Override protected void onMeasure(int widthSpec,int heightSpec) {
        int width=MeasureSpec.getSize(widthSpec);
        int height=(int)(160*getResources().getDisplayMetrics().density);
        setMeasuredDimension(width,resolveSize(height,heightSpec));
    }
    @Override protected void onDraw(Canvas c) {
        super.onDraw(c);
        float d=getResources().getDisplayMetrics().density;
        paint.setColor(warm); paint.setStyle(Paint.Style.FILL);
        c.drawRoundRect(new RectF(0,0,getWidth(),getHeight()),18*d,18*d,paint);
        int n=stops.size(); if(n==0)return;
        float left=22*d,right=getWidth()-22*d,y=getHeight()*.48f;
        if(n>1){
            paint.setColor(0xff91a5a2);paint.setStrokeWidth(2*d);paint.setStyle(Paint.Style.STROKE);
            c.drawLine(left,y,right,y,paint); paint.setStyle(Paint.Style.FILL);
        }
        paint.setTextAlign(Paint.Align.CENTER);
        int visible=Math.min(5,n);
        for(int i=0;i<visible;i++) {
            int index=visible==1?0:(int)Math.round(i*(n-1d)/(visible-1));
            float x=visible==1?getWidth()*.5f:left+(right-left)*i/(visible-1f);
            paint.setColor(halo);c.drawCircle(x,y,7*d,paint);
            paint.setColor(navy);c.drawCircle(x,y,4*d,paint);
            String label=stops.get(index);
            if(label.length()>15)label=label.substring(0,14)+"…";
            paint.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
            paint.setTextSize(visible>3?10*d:12*d);
            paint.setColor(navy);
            c.drawText(label,x,y-15*d,paint);
            paint.setColor(muted);paint.setTextSize(10*d);
            c.drawText(Integer.toString(index+1),x,y+25*d,paint);
        }
    }
}
