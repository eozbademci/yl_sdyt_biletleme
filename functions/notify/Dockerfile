# AWS'nin resmi Lambda Python imajı. İçinde Runtime Interface Emulator bulunur;
# fonksiyon yerelde şu adresten çağrılır:
#   POST http://notify-function:8080/2015-03-31/functions/function/invocations
FROM public.ecr.aws/lambda/python:3.12

COPY functions/notify/handler.py ${LAMBDA_TASK_ROOT}/

CMD ["handler.handler"]
