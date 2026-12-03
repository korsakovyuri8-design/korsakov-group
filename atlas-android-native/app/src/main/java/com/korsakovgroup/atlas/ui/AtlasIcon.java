package com.korsakovgroup.atlas.ui;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.view.View;

/** Small native vector-like icons; no downloadable fonts or images. */
public final class AtlasIcon extends View {
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final int kind;
    private final int color;

    public AtlasIcon(Context context, int kind, int color) {
        super(context); this.kind = kind; this.color = color;
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    }

    @Override protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        canvas.save();
        canvas.scale(getWidth() / 24f, getHeight() / 24f);
        paint.setColor(color); paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(1.65f); paint.setStrokeCap(Paint.Cap.ROUND);
        if (kind == 0) {
            canvas.drawCircle(12,12,4,paint);
            for (int i=0;i<8;i++) {
                double a=Math.PI*i/4;
                canvas.drawLine(12+(float)Math.cos(a)*7,12+(float)Math.sin(a)*7,
                        12+(float)Math.cos(a)*9,12+(float)Math.sin(a)*9,paint);
            }
        } else if (kind == 1) {
            canvas.drawRoundRect(4,5,20,21,2,2,paint);
            canvas.drawLine(4,10,20,10,paint);
            canvas.drawLine(8,3,8,7,paint); canvas.drawLine(16,3,16,7,paint);
            canvas.drawLine(8,14,12,14,paint); canvas.drawLine(8,17,16,17,paint);
        } else if (kind == 2) {
            canvas.drawRoundRect(4,3,20,21,2,2,paint);
            canvas.drawLine(12,7,12,17,paint); canvas.drawLine(7,12,17,12,paint);
        } else if (kind == 4) {
            canvas.drawCircle(12,12,9,paint);
            canvas.drawLine(8,16,11,9,paint);
            canvas.drawLine(11,9,16,8,paint);
            canvas.drawLine(16,8,13,15,paint);
            canvas.drawLine(13,15,8,16,paint);
        } else {
            canvas.drawCircle(12,7.5f,3.5f,paint);
            canvas.drawArc(5,13,19,25,180,180,false,paint);
        }
        canvas.restore();
    }
}
